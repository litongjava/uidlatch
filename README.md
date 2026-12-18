# UIDLatch

**Would a delayed score still go to the miner that did the work?** UIDLatch is an offline regression check for Bittensor validators. It follows each scored UID (a slot in the subnet roster) from dispatch to scoring, looking for a change of hotkey or registration block, or a missing slot. It reports the first observed mismatch. It never updates weights, signs a transaction or needs a node.

[Narrated walkthrough (1:10)](docs/walkthrough.mp4) · [English captions](docs/walkthrough.vtt) · [One-page pitch](docs/uidlatch-pitch.pdf) · [Integration guide](uidlatch/README.md) · [Scale test](uidlatch-scale/README.md)

## Reproduce the decision

From the repository root, with Python 3.11 or newer and no dependencies:

```sh
python3 -IB uidlatch/review.py
```

Expect `PASS` after four synthetic cases. For the interactive version, open `docs/index.html` **from a local checkout** and choose **Try the replay**. GitHub's source viewer displays HTML as text.

| Observation | UID 1 | Registration | What it tells us |
| --- | --- | --- | --- |
| Dispatch at #100 | B | #80 | The slow request went to B. |
| Refresh at #103 | D | #102 | A different miner held the slot. |
| Scoring at #108 | B | #105 | B returned with a new registration. |

Checking only the first and last hotkeys would accept B's `0.9`. Comparing registration blocks too would flag it at #108, even with no intermediate snapshot. Replay also shows **where the first recorded difference occurred**: D at #103. A separate request sent and scored at #103 keeps D's `0.2`. A hold calls for review, not automatic reassignment.

## Use in a validator test

```sh
python3 -IB -m unittest discover -s uidlatch -p test_uidlatch.py
python3 -IB uidlatch/uidlatch.py --json uidlatch/churn.json
```

The second command intentionally exits **1**: the fixture holds two of four scores. Exit `0` means no change was observed; `2` means the input could not be evaluated. Do not treat missing evidence as a pass. For private traces, pipe JSON through `--json -` on a trusted runner and keep reports local. See the [input format and optional SDK checks](uidlatch/README.md#integrate-with-a-validator-test).

In a [synthetic comparison](uidlatch-scale/README.md) of 131,072 delayed and same-block scores, the endpoint pair and replay each flagged 45,035. For 44,189 of those, replay located a mismatch before the scoring snapshot. These counts describe generated data, not live network incidence. Replay cannot establish what happened between observations.

## Project history

Built for the 2026 Bittensor Global Hackathon, Track 2. Development began December 16, 2026, before registration. AI tools assisted with implementation, testing, writing and demo production. The English narration was synthesized with an authorized custom voice. The optional SDK is installed separately. See [references and scope](uidlatch/README.md#project-history-and-license) and [MIT license](LICENSE).
