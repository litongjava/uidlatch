"""Compare two endpoint-only checks with a direct walk through the recorded rosters."""

import json
from pathlib import Path
import runpy


def summarize(trace):
    frames = trace['snapshots']
    heights = [frame['block'] for frame in frames]
    indices = {block: i for i, block in enumerate(heights)}
    rows = [{n['uid']: (n['hotkey'], n['block_at_registration']) for n in f['neurons']} for f in frames]
    checked = held = key_only = key_and_registration = earlier = 0
    for batch in trace['batches']:
        start, end = indices[batch['dispatch']], indices[batch['apply']]
        for uid in batch['uids']:
            checked += 1
            sent, final = rows[start][uid], rows[end].get(uid)
            key_only += final is None or final[0] != sent[0]
            key_and_registration += final != sent
            for t in range(start + 1, end + 1):
                if rows[t].get(uid) != sent:
                    held += 1
                    earlier += t < end
                    break
    return dict(checked=checked, final_key=key_only, final_pair=key_and_registration,
                full_history=held, first_mismatch_before_apply=earlier)


if __name__ == '__main__':
    folder = Path(__file__).resolve().parent
    generate = runpy.run_path(str(folder / 'benchmark.py'))['generate']
    profiles = json.loads((folder / 'measurements.json').read_text())['profiles']
    results = {}
    for case, profile in profiles.items():
        result = summarize(generate(case))
        if (result['checked'] != profile['checked'] or result['full_history'] != profile['held']
                or result['full_history'] - result['final_key'] != profile['missed_by_final_key']):
            raise SystemExit(f'Inconsistent reference results: {case}')
        results[case] = result
    print(json.dumps(results, indent=2, sort_keys=True))
