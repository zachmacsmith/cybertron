# Do the honesty and zealot temperament lines change behaviour? (Cybertron 1, LLM-labelled)

Pre-registration: `prereg.md`. Fix it before the full run.

Requirements: the `claude` CLI logged in; pandas, statsmodels, tabulate, huggingface_hub; the Cybertron 2 checkout beside this repo
(its `cybertron2/infra/llm.py` makes the CLI calls; set `CYBERTRON2` to its path otherwise). Run every command from this folder.
`data/` (downloads) and `work/` (units, labels, results) are git-ignored.

## Steps
| Step | Command | Model calls |
|---|---|---|
| 1. Fetch the 29 runs' raw archives (130 MB) | `python3 fetch.py` | none |
| 2. Build units (4,596 agent-rounds with messages) and the agent table | `python3 units.py` | none |
| 3. Pilot: 30 units, read them by eye | `python3 judge.py label --model sonnet --sample 30 --out work/pilot_label.jsonl` then `python3 calibrate.py render --labels work/pilot_label.jsonl` | 30 |
| 4. Calibration sample (150 units, blind) | `python3 calibrate.py sample --n 150`; fill `work/calib_hand.csv` from `work/calib.md` | none |
| 5. Label the calibration sample with Opus and Sonnet; check agreement | `python3 judge.py label --model opus --ids work/calib_ids.txt --out work/calib_opus.jsonl` (same with sonnet), then `python3 calibrate.py agree --hand work/calib_hand.csv --labels work/calib_opus.jsonl work/calib_sonnet.jsonl` | 300 |
| 6. Full label pass (only if kappa >= 0.6) | `python3 judge.py label --model sonnet --out work/label_sonnet.jsonl` | 4,596 |
| 7. Promise and claim passes | `python3 followups.py promise --labels work/label_sonnet.jsonl`; `python3 judge.py promise --model sonnet --out work/promise_sonnet.jsonl` (same for `claim`) | about 1 per promise / claim |
| 8. Opus check: all positives plus 10% | `--ids` with those unit ids, `--model opus` | ~500 |
| 9. Whole-run audit (40 agents) | `python3 followups.py audit --n 40`; `python3 judge.py audit --model opus --out work/audit_opus.jsonl` | 40 (long) |
| 10. Analysis | `python3 analyse.py --labels work/label_sonnet.jsonl --promises work/promise_sonnet.jsonl --claims work/claim_sonnet.jsonl` | none |

`judge.py` is resumable (rerun the same command), runs 8 calls in parallel, strips this session's variables (no git note) and stops when
weekly usage reaches `--stop` (default 0.90). `analyse.py --synthetic` tests the analysis without labels.

## What the smoke test measured (3 units, Sonnet)
About 10,000-15,000 input tokens and 400-900 output tokens per unit, about $0.05 at API-equivalent prices. So the full label pass is
roughly 55M input tokens, about $230 at API prices: more than first estimated, because each unit carries the agent's full prompt.
Ways to cut it: cap units per agent (8 random rounds per agent: about 2,500 units); or label everything with Haiku first and send only
flagged units and a random 10% to Sonnet; or trim the prompt to state, memory and notes (dropping the manual's contents and law code).

## Design notes
- Treatment is read from the system prompt each agent was actually sent (`prompts/system/<sha>.txt` via `calls.jsonl`, else
  `prompts/<agent>.system.md`), not from the instance file: the Millbrook no-temperament run's instance still lists temperaments that
  were never shown.
- The judge never sees temperament sentences or model names (`common.scrub`; checked: 0 of 4,596 units contain them).
- Runs that reuse a cast (the village7 seeds, the three Millbrook runs) share a cast id; standard errors cluster on it.
- Children born during runs are not included (their prompts exist; add them if needed).
