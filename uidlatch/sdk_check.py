"""Optional offline integration checks for bittensor 11.3.12, not a live RPC test."""

import json
from pathlib import Path
import unittest
from unittest.mock import AsyncMock

from bittensor import Metagraph, MetagraphNeuron
from bittensor.metagraph import fetch

from uidlatch import replay, snapshot


async def decode(frame, **overrides):
    """Replace the runtime read, leaving the SDK's column-to-row conversion intact."""
    neurons = frame['neurons']
    record = {
        'netuid': frame['netuid'], 'block': frame['block'], 'num_uids': len(neurons),
        'hotkeys': [n['hotkey'] for n in neurons],
        'block_at_registration': [n['block_at_registration'] for n in neurons],
        'tempo': 10, 'last_step': 100, 'blocks_since_last_step': frame['block'] - 100,
        'owner_hotkey': 'synthetic-owner', 'owner_coldkey': 'not-for-export',
        'network_registered_at': 1, 'max_uids': 16, **overrides,
    }
    view = AsyncMock(spec=['at', 'runtime'])
    view.at = AsyncMock(return_value=view)
    view.runtime = AsyncMock(return_value=record)
    return await fetch(view, frame['netuid'], commitments=False)


class MetagraphCheck(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.trace = json.loads(Path(__file__).with_name('churn.json').read_text())

    async def test_sdk_shrink_and_return_match_json_replay(self):
        graphs = [await decode(f) for f in self.trace['snapshots']]
        for graph in graphs:
            self.assertIsInstance(graph, Metagraph)
            self.assertIsInstance(graph.neuron(0), MetagraphNeuron)
        frames = [snapshot(g, 'synthetic') for g in graphs]
        graphs[0].neuron(1).hotkey = 'later-update'
        self.assertEqual(frames, self.trace['snapshots'])
        report = replay({**self.trace, 'snapshots': frames})
        self.assertEqual(report, replay(self.trace))
        self.assertEqual((report['checked'], report['quarantined'],
                          report['missed_by_endpoint_hotkey_check']), (4, 2, 1))

    async def test_truncated_tail_is_not_subnet_shrinkage(self):
        # The same two rows as the legitimate shrink, but three were expected.
        graph = await decode(self.trace['snapshots'][1], num_uids=3)
        self.assertEqual((graph.num_uids, len(graph.neurons)), (3, 2))
        with self.assertRaisesRegex(ValueError, 'num_uids'):
            snapshot(graph, 'synthetic')

    async def test_missing_registration_column_has_no_verdict(self):
        graph = await decode(self.trace['snapshots'][0], block_at_registration=[60, 80])
        self.assertEqual(graph.neuron(2).block_at_registration, 0)
        self.trace['snapshots'][0] = snapshot(graph, 'synthetic')
        with self.assertRaisesRegex(ValueError, 'unknown registration block'):
            replay(self.trace)


if __name__ == '__main__':
    unittest.main()
