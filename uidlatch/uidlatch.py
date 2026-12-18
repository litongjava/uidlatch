"""Offline replay of delayed Bittensor reward batches against metagraph snapshots."""

import argparse
from bisect import bisect_right
import json
import math
from pathlib import Path
import sys


def snapshot(graph, network):
    """Copy only the fields needed from a row-oriented SDK Metagraph."""
    neurons = [dict(uid=n.uid, hotkey=n.hotkey, block_at_registration=n.block_at_registration)
               for n in graph.neurons]
    # A missing tail still has contiguous UIDs. Check before dropping SDK metadata.
    expected = number(getattr(graph, 'num_uids', len(neurons)), 'num_uids', 65536)
    if expected != len(neurons):
        raise ValueError(f'num_uids={expected} but copied {len(neurons)} neurons at block {graph.block}')
    return {
        'network': network, 'netuid': graph.netuid, 'mechid': graph.mechid,
        'block': graph.block, 'neurons': neurons,
    }


def fields(row, names):
    if not isinstance(row, dict) or set(row) != set(names.split()):
        raise ValueError(f'expected exactly these fields: {names}')


def number(value, name, maximum=2**64 - 1):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f'invalid {name}')
    return value


def label(value, name):
    if not isinstance(value, str) or not 1 <= len(value) <= 128 or not value.isprintable() or value.strip() != value:
        raise ValueError(f'invalid {name}')
    return value


def rows(value, name):
    if not isinstance(value, list) or not value:
        raise ValueError(f'{name} must be a nonempty array')
    return value


def roster(frame):
    block = number(frame['block'], 'block')
    identities = {}
    seen = set()
    for neuron in rows(frame['neurons'], 'neurons'):
        fields(neuron, 'uid hotkey block_at_registration')
        uid = number(neuron['uid'], 'uid', 65535)
        key = label(neuron['hotkey'], 'hotkey')
        registered = number(neuron['block_at_registration'], 'registration block', block)
        if uid in identities or key in seen:
            raise ValueError(f'duplicate uid or hotkey at block {block}')
        if not registered:
            raise ValueError('unknown registration block: supply a full metagraph')
        identities[uid] = (key, registered)
        seen.add(key)
    if set(identities) != set(range(len(identities))):
        raise ValueError('expected the full contiguous UID roster, not a filtered view')
    return identities


def index_frames(frames):
    """Record changes once; a batch needs only the first change after dispatch."""
    scope = None
    snapshots = {}
    changes = {}
    previous = {}
    for frame in rows(frames, 'snapshots'):
        fields(frame, 'network netuid mechid block neurons')
        current = (label(frame['network'], 'network'), number(frame['netuid'], 'netuid', 65535),
                   number(frame['mechid'], 'mechid', 255))
        if scope is not None and scope != current:
            raise ValueError('mixed network, subnet or mechanism')
        scope = current
        now = roster(frame)
        height = frame['block']
        if snapshots and height <= next(reversed(snapshots)):
            raise ValueError('snapshot blocks must increase strictly')
        for uid in previous:
            if previous[uid] != now.get(uid):
                changes.setdefault(uid, []).append(height)
        snapshots[height] = now
        previous = now
    return scope, snapshots, changes


def identity(pair):
    if pair is None:
        return None
    return {'hotkey': pair[0], 'block_at_registration': pair[1]}


def replay(trace):
    fields(trace, 'snapshots batches')
    scope, frames, changes = index_frames(trace['snapshots'])
    network, netuid, mechid = scope
    reports = []
    seen = set()
    total = stale = missed = 0
    for batch in rows(trace['batches'], 'batches'):
        fields(batch, 'id dispatch apply uids rewards')
        name = label(batch['id'], 'batch ID')
        if name in seen:
            raise ValueError('duplicate batch ID')
        seen.add(name)
        start = number(batch['dispatch'], 'dispatch')
        end = number(batch['apply'], 'apply')
        if start > end or start not in frames or end not in frames:
            raise ValueError('need exact dispatch and apply snapshots in time order')
        uids = rows(batch['uids'], 'uids')
        rewards = rows(batch['rewards'], 'rewards')
        if len(uids) != len(rewards):
            raise ValueError('uids and rewards must have the same length')
        unique = set()
        keep, reject = [], []
        for uid, reward in zip(uids, rewards):
            number(uid, 'uid', 65535)
            if uid in unique or uid not in frames[start]:
                raise ValueError(f'unknown or duplicate dispatch UID {uid}')
            unique.add(uid)
            if type(reward) not in (int, float) or not math.isfinite(reward):
                raise ValueError('expected a finite numeric reward')
            total += 1
            events = changes.get(uid, ())
            i = bisect_right(events, start)
            if i == len(events) or events[i] > end:
                keep.append({'uid': uid, 'reward': reward})
                continue
            first = events[i]
            original, at_break, final = frames[start][uid], frames[first].get(uid), frames[end].get(uid)
            if at_break is None:
                reason = 'slot_removed'
            elif original[0] != at_break[0]:
                reason = 'hotkey_changed'
            else:
                reason = 'registration_changed'
            same_key = final is not None and original[0] == final[0]
            stale += 1
            missed += int(same_key)
            reject.append({'uid': uid, 'reward': reward, 'reason': reason,
                           'first_observed_change': first, 'dispatch_identity': identity(original),
                           'changed_to': identity(at_break), 'apply_identity': identity(final),
                           'endpoint_hotkey_check_would_pass': same_key})
        reports.append({'id': name, 'dispatch': start, 'apply': end, 'keep': keep, 'quarantine': reject})
    return {'network': network, 'netuid': netuid, 'mechid': mechid, 'observations': len(frames),
            'checked': total, 'quarantined': stale, 'missed_by_endpoint_hotkey_check': missed,
            'batches': reports}


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate JSON field')
    return obj


def html_report(trace, report):
    """Show the replay's verdicts alongside the observed slots, not a JS reimplementation."""
    heights = {frame['block']: i for i, frame in enumerate(trace['snapshots'])}
    scored = set()
    batches = []
    for source, result in zip(trace['batches'], report['batches']):
        held = {item['uid']: item for item in result['quarantine']}
        scores = []
        for uid, reward in zip(source['uids'], source['rewards']):
            scored.add(uid)
            item = held.get(uid)
            scores.append({
                'uid': uid, 'reward': str(reward),
                'reason': item['reason'] if item else None,
                'first': heights[item['first_observed_change']] if item else None,
                'missed': item['endpoint_hotkey_check_would_pass'] if item else False,
            })
        batches.append({'id': result['id'], 'start': heights[result['dispatch']],
                        'end': heights[result['apply']], 'scores': scores})

    # Block heights can exceed JS's exact integer range. Use array indices for navigation.
    frames = [{'block': str(frame['block']), 'slots': {
        n['uid']: [n['hotkey'], str(n['block_at_registration'])]
        for n in frame['neurons'] if n['uid'] in scored
    }} for frame in trace['snapshots']]
    data = {**report, 'batches': batches, 'frames': frames}
    # A label may contain </script> even inside application/json.
    payload = json.dumps(data, allow_nan=False, separators=(',', ':')).replace('<', r'\u003c')
    template = Path(__file__).with_name('replay.template.html').read_text(encoding='utf-8')
    return template.replace('<!--REPLAY_DATA-->', payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', help='JSON trace, or - for stdin')
    output = parser.add_mutually_exclusive_group()
    output.add_argument('--json', action='store_true', help='include per-reward replay evidence')
    output.add_argument('--html', action='store_true', help='print a standalone offline replay to stdout')
    args = parser.parse_args()
    try:
        text = sys.stdin.read() if args.trace == '-' else Path(args.trace).read_text(encoding='utf-8')
        trace = json.loads(text, object_pairs_hook=unique_object)
        report = replay(trace)
        if args.html:
            sys.stdout.buffer.write(html_report(trace, report).encode('utf-8'))
    except (OSError, ValueError, OverflowError, RecursionError) as error:
        print(f'No verdict: {error}', file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
    elif not args.html:
        print('{network} / SN{netuid} / mechanism {mechid} | {observations} snapshots'.format(**report))
        for batch in report['batches']:
            print('{id}  #{dispatch} -> #{apply}'.format(**batch))
            for item in batch['quarantine']:
                note = ' (same final hotkey)' if item['endpoint_hotkey_check_would_pass'] else ''
                print('  UID {uid}: hold {reward}, {reason} at #{first_observed_change}'.format(**item) + note)
        print('{quarantined}/{checked} held; endpoint hotkey checks miss {missed_by_endpoint_hotkey_check}'.format(**report))
    return int(report['quarantined'] > 0)


if __name__ == '__main__':
    sys.exit(main())
