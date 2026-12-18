# UIDLatch

**Would this late score still go to the miner that did the work?**

An offline regression check for Bittensor subnet developers. A UID is a slot in a subnet's metagraph (the roster of neurons at a block). If work outlives a roster refresh, keeping the numeric UID alone can associate a reward with a different miner. Even a matching final hotkey can hide a new registration. UIDLatch compares recorded batches with the observed roster history. It never connects to a node, loads a wallet, signs or sets weights.

## Try it

Python 3.11+, standard library only. From this directory, run one offline check:

```sh
python3 -IB review.py
```

Expect **PASS** and exit `0`. This runs the actual CLI on the included trace and three variations, without changing any files. Compare the last two rows of evidence for the slow batch:

| Observations for UID 1 | First mismatch the checker can see | Decision |
| --- | --- | --- |
| Fast batch: #103 only | None (D throughout the batch) | Keep 0.2 |
| Slow batch: #100 → #103 → #108 | Different hotkey D at #103 | Hold 0.9 |
| Slow batch: #100 → #108 only | B's registration changed from #80 to #105, visible at #108 | Hold 0.9 |

If the registration height is missing, there is **no verdict**. The review succeeds only if the CLI makes that distinction. To use the underlying checker directly:

```sh
python3 -IB uidlatch.py churn.json          # intentional exit 1
python3 -IB uidlatch.py --json - < churn.json
python3 -IB -m unittest discover -s . -p test_uidlatch.py -v
```

The included trace is **synthetic**, not network activity. A fast batch at block 103 is unaffected. The slower batch was dispatched at 100 and scored at 108. UID 1 went B → D → B, and UID 2 disappeared before being filled by E. Only UID 0 is stable in the slow batch. Expect **2 of 4 rewards held**, including one an endpoint hotkey check would miss. The numbers are scoring inputs, not TAO or estimated earnings.

## Walk through the evidence offline

Keep `replay.template.html` beside `uidlatch.py`. On a POSIX shell, generate the interactive report from the same trace as the CI check:

```sh
python3 -IB uidlatch.py --html churn.json > replay.html || test "$?" -eq 1
```

Open **`replay.html`** directly in a browser with JavaScript enabled. No server, packages or network are needed. The template alone is not the report. Python computes the verdicts; the page displays them and lets you explore the observations. The command accepts exit 1 because this example intentionally catches stale scores. Exit 2 produces no report.

1. The report selects **slow → UID 1**. A hotkey-only check passes **B → B**, but UIDLatch holds score **0.9**. At the selected refresh (#103), **D**, registered at #102, occupies the slot.
2. Press **←** to see the original B (registered #80). Select the **Score #108** card. B is back, but registered at #105. Moving between observations does not undo the hold.
3. Compare **fast → UID 1**: both endpoints use #103, so **0.2** stays with D. In **slow → UID 2** the middle slot is absent. In **slow → UID 0** the identity never changes.

To inspect a different fixture, replace `churn.json` with its path. Reports contain the batch labels, scores and observed identities for scored UIDs; only share traces suitable for disclosure. The report shows recorded events, not unobserved blocks.

## Integrate with a validator test

The [subnet template](https://github.com/RaoFoundation/bittensor-subnet-template/blob/539b77c30d60dea236ab1c48a3bde7f495caf516/template/base/validator.py#L286-L364) already resets scores for changed hotkeys when resyncing and scatters batch rewards by UID. This tool asks a separate question about **in-flight work** in custom asynchronous pipelines. It does not assert that the template runs these steps out of order.

Record a full snapshot when dispatching a request, on every refresh, and at scoring time. Store the actual block of the **roster used** at each end; don't substitute wall time. For row-based [SDK Metagraph objects](https://github.com/RaoFoundation/subtensor/blob/536013fa7f00bff3aa254cc818d80d64da4772c9/sdk/python/bittensor/metagraph.py#L128-L196), the adapter copies only public membership fields:

```python
from uidlatch import replay, snapshot

# Existing, synchronized SDK objects from your own fixture, in increasing block order.
frames = [snapshot(graph, network="localnet") for graph in observed_graphs]
report = replay({"snapshots": frames, "batches": [{
    "id": "round-4", "dispatch": frames[0]["block"], "apply": frames[-1]["block"],
    "uids": [1, 0], "rewards": [0.9, 0.4],
}]})
assert not report["quarantined"], report["batches"]
```

For other clients, export the JSON shape in `churn.json`. Use one network label, netuid and mechanism per trace; full contiguous UIDs starting at zero; unique hotkeys; positive `block_at_registration` values. Batch IDs are unique. Both heights must exist; UIDs and rewards are paired by position and duplicates are rejected. A single snapshot can serve several batches. **Do not include private keys or raw wallets.**

The CLI accepts a path or `-` for stdin. Use `--json` to retain the original, first changed and final identities with each rejected score. In CI distinguish `0` (no observed identity changes), `1` (quarantine for review), and `2` (no verdict: unsupported or invalid trace). Empty batches, unknown registration heights and gaps in UID numbering are rejected.

## Reproduce the SDK check (optional)

At block 103, UIDs 0 and 1 are present. Did the subnet shrink from three miners to two, or did an exporter drop the last row? Both lists look contiguous. `snapshot()` checks the SDK's `num_uids` before discarding metadata. A reported count of two allows replay; three raises `ValueError` instead of inventing a removal. Treat this as **no verdict**, not an empty roster. Raw JSON and clients without an independent count cannot distinguish the two cases. Always supply full snapshots.

Use a separate environment with Python 3.11 and [bittensor 11.3.12](https://pypi.org/project/bittensor/11.3.12/). Only installation needs network access:

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: bittensor==11.3.12
.venv/bin/python -IB -m unittest discover -s . -p sdk_check.py -v
```

The three checks use the SDK's `metagraph.fetch` with a synthetic runtime response, not a chain connection. Real `Metagraph` and `MetagraphNeuron` objects reproduce the JSON verdict (2 of 4 held, 1 missed by endpoint checks). A truncated roster and a missing registration height produce no verdict. No wallet, RPC endpoint or sample of real miners is involved.

## Why replay the middle?

The index records the observed block at each UID change, including removal. For each dispatched UID a binary search finds the first change **strictly after dispatch and at or before apply**. Even if the original key later returns, the result stays quarantined. The witness is the first *observed* mismatch, not necessarily the real block of removal. A new registration block can still reveal a replacement when only two snapshots exist.

This checks recorded identity continuity only. It cannot detect an unobserved round-trip with identical endpoint data, prove the input comes from a finalized chain, validate a miner's answer, or simulate Yuma consensus. It does not mutate scores or prescribe how to normalize a filtered batch. No assertions about actual subnets are made.

## Project history and license

Built for the 2026 Bittensor Global Hackathon, Track 2 (Developer Tools & Infrastructure). Work started on December 16, 2026, during the event, before registration. The replay engine, fixture, SDK adapter, tests, interactive report and review script were built for this entry with AI assistance. There was no earlier UIDLatch codebase. The upstream validator template and SDK linked above are references; the optional SDK is installed separately. The fixture is synthetic and the demo does not represent a live deployment.

The source and its documentation are provided under the [MIT License](LICENSE).
