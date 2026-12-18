# UIDLatch | Does replay add anything beyond checking the endpoints?

**It locates the first recorded mismatch.** In the high-churn fixture, comparing the first and last hotkeys flagged 13,083 scores. Adding the registration block at both endpoints flagged all 45,035 scores that UIDLatch held. Replay did **not** flag additional scores over that stronger baseline here. For 44,189 of those holds it identified a mismatching observation **before** the scoring snapshot. This gives a maintainer an earlier recorded block to inspect, not an earlier real-time alert.

For example, if B at registration #80 sends a result and B appears again under registration #105, the endpoints establish that the registration changed. They do not tell the maintainer that D occupied the slot at #103. That observation comes from replay.

## Evidence from synthetic data

| Case | Snapshots | Batches | Scores | Final key flags | Final pair flags | Replay holds | Mismatch seen before scoring |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Small | 64 | 128 | 2,048 | 189 | 623 | 623 | 599 |
| Stable | 1,024 | 2,048 | 131,072 | 0 | 0 | 0 | 0 |
| Churn | 1,024 | 2,048 | 131,072 | 13,083 | 45,035 | 45,035 | 44,189 |

Both endpoint checks flag an absent final slot. The pair is `(hotkey, block_at_registration)`. A hold means review the score, not reject a miner or make a transfer. In the churn case the first mismatch was a different hotkey for 21,911 scores, the same key with a different registration for 21,916, and a missing slot for 1,208. **These counts are properties of a deliberately constructed fixture, not estimates of network error rates.**

## Reproduce offline

From `uidlatch-scale/` on Linux with Python 3.11+, after extracting the full archive:

```sh
python3 -IB benchmark.py ../uidlatch/uidlatch.py
python3 -IB endpoints.py
```

The first command executes the supplied checker. Use only a trusted source file. It prints fresh JSON; `--case small` runs just the smallest case. Compare the counts and `batches_sha256` with [measurements.json](measurements.json), not the timing. The digest covers ordered, compact, key-sorted JSON batches, each followed by a newline. The second command independently evaluates both baselines and the first mismatch on regenerated data; compare with [comparison.json](comparison.json). Neither command writes a report to disk or needs the SDK, a node, a wallet or an API key. The companion ZIP includes the unchanged engine for this measurement, not the entire app.

The generator uses blocks three apart, reverses row order on alternating frames, and varies batch delays from zero up to the end of the trace. Stable keeps the same roster. Small and Churn alternate some keys, re-register others and periodically remove and refill the last four slots. These patterns emphasize edge cases; they do not model the likelihood of any chain event. A direct scan of a separately regenerated trace compares every kept and held score, reason, first observed change, identity and endpoint result with the indexed checker. The script stops on disagreement, missing coverage or non-repeatable decisions.

## Local cost, not a production guarantee

| Case | Max slots | Roster rows | Median replay time | Highest process RSS through replay |
| --- | ---: | ---: | ---: | ---: |
| Small | 64 | 4,064 | 6.39 ms | 20.80 MiB |
| Stable | 256 | 262,144 | 338.31 ms | 146.67 MiB |
| Churn | 256 | 261,632 | 493.64 ms | 174.72 MiB |

Recorded 2026-12-18 UTC on Linux x86-64, AMD Ryzen 7 8745H, Python 3.11.2, with networking disabled and a 768 MiB per-process virtual address limit. Three fresh processes per case, run sequentially. Wall time covers `replay(trace)` only: validation, indexing and report construction. It excludes startup, synthetic data generation, JSON I/O, reference checking and HTML rendering. Peak RSS is the process high-water mark sampled immediately after replay, **including** Python and the in-memory input, not just the index. Times and memory vary by host. No claim of a speed advantage over other methods is made.
