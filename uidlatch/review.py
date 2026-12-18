"""Replay the synthetic fixture with and without the intermediate observation."""

import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent


def check(trace, code):
    run = subprocess.run([sys.executable, '-IB', str(ROOT / 'uidlatch.py'), '--json', '-'],
                         input=json.dumps(trace), text=True, capture_output=True, timeout=10)
    if run.returncode != code:
        raise SystemExit(f'Expected exit {code}, got {run.returncode}. {run.stderr.strip()}')
    if code == 2:
        if run.stdout or not run.stderr.startswith('No verdict: unknown registration block'):
            raise SystemExit('Expected a registration error without a score report.')
        return
    return json.loads(run.stdout)


def main():
    trace = json.loads((ROOT / 'churn.json').read_text(encoding='utf-8'))
    fast, slow = trace['batches']
    first, _, last = trace['snapshots']
    stable = check({**trace, 'batches': [fast]}, 0)
    if stable['batches'][0]['keep'] != [{'uid': 1, 'reward': 0.2}]:
        raise SystemExit('Fast score did not stay with UID 1.')
    print('0  Fast batch only: keep 0.2 at #103.')

    full = check(trace, 1)
    totals = full['quarantined'], full['checked'], full['missed_by_endpoint_hotkey_check']
    held, removed = full['batches'][1]['quarantine']
    if totals != (2, 4, 1) or (removed['uid'], removed['reason']) != (2, 'slot_removed'):
        raise SystemExit('Unexpected score counts or missing slot evidence.')
    print('1  Full trace: 2/4 held; a final-hotkey check misses 1.')

    # Removing #103 also removes the only observation supporting the fast batch.
    endpoints = {'snapshots': [first, last], 'batches': [slow]}
    late = check(endpoints, 1)['batches'][0]['quarantine'][0]
    for case, item, reason, block in [('With #103', held, 'hotkey_changed', 103),
                                      ('Without #103', late, 'registration_changed', 108)]:
        if (item['uid'], item['reward'], item['reason'], item['first_observed_change'],
                item['endpoint_hotkey_check_would_pass']) != (1, 0.9, reason, block, True):
            raise SystemExit('Unexpected witness for UID 1.')
        print(f'1  {case}: hold slow UID 1 score 0.9; first evidence: {reason} at #{block}.')

    returning = next(row for row in last['neurons'] if row['uid'] == 1)
    returning['block_at_registration'] = 0
    check(endpoints, 2)
    print('2  Unknown registration: no verdict and no score output.')
    print('PASS: all four synthetic cases matched the expected CLI results.')


if __name__ == '__main__':
    main()
