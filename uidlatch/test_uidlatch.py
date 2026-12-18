from itertools import product
import json
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import unittest

from uidlatch import html_report, replay, snapshot


ROOT = Path(__file__).resolve().parent


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.trace = json.loads((ROOT / 'churn.json').read_text())

    def test_delayed_batch_cannot_inherit_a_reused_uid(self):
        result = replay(self.trace)
        self.assertEqual((result['checked'], result['quarantined']), (4, 2))
        self.assertEqual(result['missed_by_endpoint_hotkey_check'], 1)
        fast, slow = result['batches']
        self.assertEqual(fast['keep'], [{'uid': 1, 'reward': 0.2}])
        self.assertEqual(slow['keep'], [{'uid': 0, 'reward': 0.4}])
        first, second = slow['quarantine']
        self.assertEqual(first['reason'], 'hotkey_changed')
        self.assertEqual(first['first_observed_change'], 103)
        self.assertEqual(first['changed_to']['hotkey'], 'D')
        self.assertEqual(first['apply_identity']['hotkey'], 'B')
        self.assertTrue(first['endpoint_hotkey_check_would_pass'])
        self.assertEqual(second['reason'], 'slot_removed')
        self.assertIsNone(second['changed_to'])

    def test_same_key_new_registration_without_intermediate_observation(self):
        self.trace['snapshots'].pop(1)
        self.trace['batches'].pop(0)
        self.trace['snapshots'][1]['neurons'].reverse()
        item = replay(self.trace)['batches'][0]['quarantine'][0]
        self.assertEqual((item['reason'], item['first_observed_change']), ('registration_changed', 108))

    def test_exhaustive_first_break_against_direct_scan(self):
        # Each observed slot may be stable, replaced or absent. Include ABA returns.
        for keys in product('AB-', repeat=5):
            frames, batches, expected = [], [], []
            for i, key in enumerate(keys):
                nodes = [dict(uid=0, hotkey='anchor', block_at_registration=1)]
                if key != '-':
                    nodes.append(dict(uid=1, hotkey=key, block_at_registration=2))
                frames.append(dict(network='test', netuid=1, mechid=0, block=i+10, neurons=nodes))
                if key == '-':
                    continue
                for j in range(i, len(keys)):
                    batches.append(dict(id=f'{i}-{j}', dispatch=i+10, apply=j+10, uids=[1], rewards=[0]))
                    expected.append(next((k+10 for k in range(i+1, j+1) if keys[k] != key), None))
            if batches:
                out = replay(dict(snapshots=frames, batches=batches))
                observed = [b['quarantine'][0]['first_observed_change'] if b['quarantine'] else None
                            for b in out['batches']]
                self.assertEqual(observed, expected, keys)

    def test_adapter_freezes_only_public_scoring_fields(self):
        neuron = SimpleNamespace(uid=0, hotkey='A', block_at_registration=2, coldkey='unused')
        graph = SimpleNamespace(netuid=3, mechid=1, block=10, neurons=[neuron])
        frame = snapshot(graph, 'offline')
        neuron.hotkey = 'B'
        self.assertEqual(frame['neurons'], [dict(uid=0, hotkey='A', block_at_registration=2)])

    def test_adapter_checks_declared_count_before_discarding_metadata(self):
        neuron = SimpleNamespace(uid=0, hotkey='A', block_at_registration=2)
        graph = SimpleNamespace(netuid=3, mechid=1, block=10, neurons=[neuron], num_uids=1)
        self.assertNotIn('num_uids', snapshot(graph, 'offline'))
        for count in (0, 2, True, 1.0, None, '1'):
            graph.num_uids = count
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, 'num_uids'):
                snapshot(graph, 'offline')

    def test_bad_frames_give_no_verdict(self):
        for update in [dict(network='other'), dict(mechid=1), dict(netuid=7), dict(block=100),
                       dict(block=True), dict(neurons=[]), dict(extra='unexpected')]:
            with self.subTest(update=update), self.assertRaises(ValueError):
                frames = self.trace['snapshots'].copy()
                frames[1] = {**frames[1], **update}
                replay({**self.trace, 'snapshots': frames})
        for update in [dict(uid=1), dict(uid=4), dict(hotkey='B'), dict(block_at_registration=101),
                       dict(block_at_registration=0), dict(hotkey=''), dict(uid=False)]:
            frame = self.trace['snapshots'][0]
            node = frame['neurons'][0]
            with self.subTest(update=update), self.assertRaises(ValueError):
                replay(dict(snapshots=[{**frame, 'neurons': [{**node, **update}, *frame['neurons'][1:]]}],
                            batches=[dict(id='x', dispatch=100, apply=100, uids=[0], rewards=[1])]))

    def test_bad_batches_give_no_verdict(self):
        for update in [dict(dispatch=101), dict(apply=109), dict(apply=100), dict(uids=[2]),
                       dict(uids=[1, 1], rewards=[0, 1]), dict(rewards=[1, 2]), dict(id='slow'),
                       dict(rewards=[float('nan')]), dict(rewards=[float('inf')]), dict(rewards=[True])]:
            with self.subTest(update=update), self.assertRaises(ValueError):
                fast, slow = self.trace['batches']
                replay({**self.trace, 'batches': [{**fast, **update}, slow]})

    def test_cli_exit_contract(self):
        def run(text):
            return subprocess.run([sys.executable, '-IB', str(ROOT / 'uidlatch.py'), '-', '--json'],
                                  text=True, input=text, capture_output=True, timeout=5)
        held = run(json.dumps(self.trace))
        self.assertEqual(held.returncode, 1)
        self.assertEqual(json.loads(held.stdout), replay(self.trace))
        self.trace['batches'].pop()
        self.assertEqual(run(json.dumps(self.trace)).returncode, 0)
        for text in ('{"snapshots":[],"snapshots":[]}', '{', 'null', '{"batches":null}'):
            bad = run(text)
            self.assertEqual((bad.returncode, bad.stdout), (2, ''))
            self.assertIn('No verdict:', bad.stderr)

    def test_html_uses_replay_witnesses_in_dispatch_order(self):
        for frame in self.trace['snapshots']:
            frame['neurons'].reverse()
        report = replay(self.trace)
        page = html_report(self.trace, report)
        data = json.loads(page.split('id="replay">')[1].split('</script>')[0])
        self.assertEqual(data['missed_by_endpoint_hotkey_check'], 1)
        fast, slow = data['batches']
        self.assertEqual((fast['start'], fast['end']), (1, 1))
        self.assertEqual((slow['start'], slow['end']), (0, 2))
        self.assertEqual([s['uid'] for s in slow['scores']], [1, 0, 2])
        self.assertEqual([f['slots'].get('1') for f in data['frames']],
                         [['B', '80'], ['D', '102'], ['B', '105']])
        self.assertNotIn('2', data['frames'][1]['slots'])
        for batch, original in zip(data['batches'], report['batches']):
            for score in batch['scores']:
                if score['first'] is None:
                    self.assertIn({'uid': score['uid'], 'reward': float(score['reward'])}, original['keep'])
                    continue
                witness = next(r for r in original['quarantine'] if r['uid'] == score['uid'])
                self.assertEqual(score['missed'], witness['endpoint_hotkey_check_would_pass'])
                self.assertEqual(score['reason'], witness['reason'])
                self.assertEqual(data['frames'][score['first']]['block'], str(witness['first_observed_change']))

    def test_html_treats_labels_as_data_and_preserves_large_integers(self):
        name = '</script><script>throw Error(1)</script>'
        high = 2**64 - 1
        self.trace['batches'] = [dict(id=name, dispatch=100, apply=high, uids=[1], rewards=[high])]
        self.trace['snapshots'].pop(1)
        last = self.trace['snapshots'][-1]
        last['block'] = high
        last['neurons'][1]['block_at_registration'] = high - 1
        last['neurons'][0]['hotkey'] = 'unscored-miner'
        page = html_report(self.trace, replay(self.trace))
        self.assertNotIn(name, page)
        self.assertNotIn('unscored-miner', page)
        self.assertEqual(page.count('</script>'), 2)
        data = json.loads(page.split('id="replay">')[1].split('</script>')[0])
        self.assertEqual(data['batches'][0]['id'], name)
        self.assertEqual(data['frames'][1], {'block': str(high), 'slots': {'1': ['B', str(high-1)]}})
        score = data['batches'][0]['scores'][0]
        self.assertEqual((score['first'], score['reason'], score['reward']),
                         (1, 'registration_changed', str(high)))

    def test_html_cli_only_prints_reports_for_valid_traces(self):
        def run(text, *flags):
            return subprocess.run([sys.executable, '-IB', str(ROOT / 'uidlatch.py'), '--html', '-', *flags],
                                  text=True, input=text, capture_output=True, timeout=5)
        for code in (1, 0):
            result = run(json.dumps(self.trace))
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertEqual(result.stdout, html_report(self.trace, replay(self.trace)))
            self.trace['batches'].pop()
        for bad in (run(json.dumps(self.trace)), run('{"batches":[],"batches":[]}'), run('{}', '--json')):
            self.assertEqual((bad.returncode, bad.stdout), (2, ''))
