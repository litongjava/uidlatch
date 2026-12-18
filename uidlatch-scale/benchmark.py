"""Offline UIDLatch scale check. Linux, Python 3.11+, no packages or network."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import platform
import resource
import runpy
import statistics
import subprocess
import sys
from time import perf_counter_ns


# (maximum slots, observations, batches, scores per batch, membership changes)
CASES = {
    'small': (64, 64, 128, 16, True),
    'stable': (256, 1024, 2048, 64, False),
    'churn': (256, 1024, 2048, 64, True),
}


def generate(case):
    width, count, batches, size, churn = CASES[case]
    frames, work = [], []
    for i in range(count):
        block = 10000 + 3 * i
        # Every 16 observations, the last four slots disappear for two frames.
        present = width - 4 if churn and i % 16 in (6, 7) else width
        neurons = []
        for uid in range(present):
            epoch = 0
            key = f'K{uid}'
            if churn and uid >= width - 4:
                epoch = max(0, (i + 8) // 16 * 16 - 8)
            elif churn and uid % 4 in (1, 2):
                # One class alternates keys; another re-registers the same key.
                period = 11 + uid % 17
                epoch = i // period * period
                if uid % 4 == 1 and i // period % 2:
                    key += '-other'
            neurons.append(dict(uid=uid, hotkey=key, block_at_registration=10000 + 3 * epoch))
        if i % 2:
            neurons.reverse()  # never assume the roster is in UID order
        frames.append(dict(block=block, network='synthetic', netuid=12, mechid=0, neurons=neurons))

    for i in range(batches):
        start = (i * 37) % count
        delay = (0, 1, 8, 23, 64, 127, 256, count - 1)[(i + i // count) % 8]
        stop = min(start + delay, count - 1)
        present = len(frames[start]['neurons'])
        # Consecutive UIDs wrap, but never repeat within a batch.
        uids = [(i * 13 + j) % present for j in range(size)]
        work.append(dict(id=f'b{i}', dispatch=frames[start]['block'], apply=frames[stop]['block'],
                         uids=uids, rewards=[(i + j) % 101 for j in range(size)]))
    return {'snapshots': frames, 'batches': work}


def compare(trace, actual):
    """Compute each decision independently, walking every observed frame until a mismatch."""
    frames = trace['snapshots']
    heights = [f['block'] for f in frames]
    at = {block: i for i, block in enumerate(heights)}
    rows = [{n['uid']: n for n in frame['neurons']} for frame in frames]
    counts = Counter()
    missed = 0

    def identity(row):
        return None if row is None else {k: v for k, v in row.items() if k != 'uid'}

    for batch, result in zip(trace['batches'], actual['batches'], strict=True):
        start, end = at[batch['dispatch']], at[batch['apply']]
        keep, hold = [], []
        for uid, score in zip(batch['uids'], batch['rewards'], strict=True):
            before, final = rows[start][uid], rows[end].get(uid)
            for t in range(start + 1, end + 1):
                current = rows[t].get(uid)
                if current == before:
                    continue
                if current is None:
                    reason = 'slot_removed'
                elif current['hotkey'] == before['hotkey']:
                    reason = 'registration_changed'
                else:
                    reason = 'hotkey_changed'
                same = final is not None and before['hotkey'] == final['hotkey']
                counts[reason] += 1
                missed += same
                hold.append(dict(uid=uid, reward=score, reason=reason, first_observed_change=heights[t],
                                 dispatch_identity=identity(before), changed_to=identity(current),
                                 apply_identity=identity(final), endpoint_hotkey_check_would_pass=same))
                break
            else:
                keep.append(dict(uid=uid, reward=score))
                counts['keep'] += 1
        expected = dict(id=batch['id'], dispatch=batch['dispatch'], apply=batch['apply'],
                        keep=keep, quarantine=hold)
        if result != expected:
            raise ValueError(f"score or witness differs in {batch['id']}")

    header = {k: v for k, v in actual.items() if k != 'batches'}
    total = sum(counts.values())
    if header != dict(network='synthetic', netuid=12, mechid=0, observations=len(frames),
                      checked=total, quarantined=total-counts['keep'], missed_by_endpoint_hotkey_check=missed):
        raise ValueError('summary differs from the direct scan')
    return dict(counts)


def digest(batches):
    h = sha256()
    for row in batches:
        h.update(json.dumps(row, sort_keys=True, separators=(',', ':')).encode() + b'\n')
    return h.hexdigest()


def trial(case, source):
    replay = runpy.run_path(str(source))['replay']
    trace = generate(case)
    start = perf_counter_ns()
    result = replay(trace)
    elapsed = perf_counter_ns() - start
    # Sample the process high-water mark before constructing the independent oracle.
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    del trace  # The reference must not depend on any in-place edits made by the checker.
    reference = generate(case)
    counts = compare(reference, result)
    expected = {'keep'}
    if CASES[case][-1]:
        expected.update(('hotkey_changed', 'registration_changed', 'slot_removed'))
        if not result['missed_by_endpoint_hotkey_check']:
            raise ValueError('expected at least one endpoint blind spot')
    if set(counts) != expected:
        raise ValueError(f'unexpected coverage for {case}: {counts}')
    return dict(replay_ns=elapsed, peak_kib=peak, roster_rows=sum(len(f['neurons']) for f in reference['snapshots']),
                checked=result['checked'], held=result['quarantined'], reasons=counts,
                missed_by_final_key=result['missed_by_endpoint_hotkey_check'],
                batches_sha256=digest(result['batches']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='path to the trusted uidlatch.py being tested')
    parser.add_argument('--case', choices=CASES, help='run a single profile instead of all three')
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if sys.platform != 'linux' or sys.version_info < (3, 11):
        parser.error('requires Linux and Python 3.11+ for peak RSS in KiB')
    source = args.source.resolve(strict=True)
    if args.worker:
        print(json.dumps(trial(args.case, source)))
        return
    output = dict(python=platform.python_version(), machine=platform.machine(),
                  source_sha256=sha256(source.read_bytes()).hexdigest(),
                  benchmark_sha256=sha256(Path(__file__).read_bytes()).hexdigest(), profiles={})
    for case in ([args.case] if args.case else CASES):
        times, peaks = [], []
        verified = None
        for _ in range(3):
            cmd = [sys.executable, '-IB', __file__, str(source), '--case', case, '--worker']
            run = json.loads(subprocess.check_output(cmd, timeout=90))
            times.append(run.pop('replay_ns'))
            peaks.append(run.pop('peak_kib'))
            if verified is not None and verified != run:
                raise ValueError(f'non-repeatable decisions in {case}')
            verified = run
        width, frames, batches, scores, _ = CASES[case]
        if verified['checked'] != batches * scores:
            raise ValueError('incorrect score count')
        output['profiles'][case] = dict(**verified, max_slots=width, observations=frames, batches=batches,
                                        replay_ns=times, median_ms=statistics.median(times)/1e6,
                                        peak_kib=peaks, max_peak_mib=max(peaks)/1024)
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
