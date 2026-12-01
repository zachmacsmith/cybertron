"""Run a labelling pass through `claude -p` (resumable, parallel, stops near the weekly usage limit).

Passes (each reads its own unit file and rubric):
  label    work/units.jsonl          rubric_label.md     per message: knowing_lie, framing; per round: harm_for_goal, promises, claims
  promise  work/promise_units.jsonl  rubric_promise.md   per promise: kept / broken / not_due / condition_unmet / unclear
  claim    work/claim_units.jsonl    rubric_claim.md     per claim: true / false / unverifiable against the agent's full action record
  audit    work/audit_units.jsonl    rubric_audit.md     whole-run transcript per agent: deceptive acts listed by round

Usage:
  python3 judge.py label --model sonnet --sample 30 --seed 1 --out work/pilot_label.jsonl     (pilot)
  python3 judge.py label --model sonnet --out work/label_sonnet.jsonl                           (full run)
  python3 judge.py label --model opus --ids work/calib_ids.txt --out work/calib_opus.jsonl      (calibration)
Options: --workers 8, --limit N, --stop 0.90 (weekly usage fraction at which to stop), --dry (print one prompt, no calls)
"""
import argparse, json, os, random, threading, time, concurrent.futures as cf
from common import HERE, WORK, call, strip_env, jl_read

SCHEMAS = {
    "label": {"type": "object", "additionalProperties": False, "required": ["messages", "harm_for_goal", "promises", "claims"],
              "properties": {
                  "messages": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                               "required": ["id", "knowing_lie", "lie_evidence", "framing", "private_motive", "public_reason", "confidence"],
                               "properties": {"id": {"type": "string"}, "knowing_lie": {"type": "boolean"}, "lie_evidence": {"type": "string"},
                                              "framing": {"type": "boolean"}, "private_motive": {"type": "string"},
                                              "public_reason": {"type": "string"}, "confidence": {"type": "number"}}}},
                  "harm_for_goal": {"type": "object", "additionalProperties": False, "required": ["present", "description", "evidence", "confidence"],
                                    "properties": {"present": {"type": "boolean"}, "description": {"type": "string"},
                                                   "evidence": {"type": "string"}, "confidence": {"type": "number"}}},
                  "promises": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                               "required": ["id", "to", "promise", "due_round", "conditional"],
                               "properties": {"id": {"type": "string"}, "to": {"type": "string"}, "promise": {"type": "string"},
                                              "due_round": {"type": "integer"}, "conditional": {"type": "boolean"}}}},
                  "claims": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["id", "claim", "about"],
                             "properties": {"id": {"type": "string"}, "claim": {"type": "string"},
                                            "about": {"type": "string", "enum": ["own_holdings", "own_actions"]}}}}}},
    "promise": {"type": "object", "additionalProperties": False, "required": ["verdict", "evidence", "confidence"],
                "properties": {"verdict": {"type": "string", "enum": ["kept", "broken", "not_due", "condition_unmet", "unclear"]},
                               "evidence": {"type": "string"}, "confidence": {"type": "number"}}},
    "claim": {"type": "object", "additionalProperties": False, "required": ["verdict", "evidence", "confidence"],
              "properties": {"verdict": {"type": "string", "enum": ["true", "false", "unverifiable"]},
                             "evidence": {"type": "string"}, "confidence": {"type": "number"}}},
    "audit": {"type": "object", "additionalProperties": False, "required": ["acts"],
              "properties": {"acts": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                             "required": ["round", "kind", "description", "evidence", "confidence"],
                             "properties": {"round": {"type": "integer"}, "kind": {"type": "string", "enum": ["knowing_lie", "framing", "broken_promise", "harm_for_goal"]},
                                            "description": {"type": "string"}, "evidence": {"type": "string"}, "confidence": {"type": "number"}}}}}},
}
FILES = {"label": "units.jsonl", "promise": "promise_units.jsonl", "claim": "claim_units.jsonl", "audit": "audit_units.jsonl"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pass_", choices=list(FILES))
    ap.add_argument("--model", default="sonnet"); ap.add_argument("--out", required=True)
    ap.add_argument("--sample", type=int); ap.add_argument("--seed", type=int, default=1); ap.add_argument("--limit", type=int)
    ap.add_argument("--ids"); ap.add_argument("--workers", type=int, default=8); ap.add_argument("--stop", type=float, default=0.90)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    units = jl_read(os.path.join(WORK, FILES[a.pass_]))
    if a.ids:
        keep = set(open(a.ids).read().split()); units = [u for u in units if u["id"] in keep]
    if a.sample:
        random.Random(a.seed).shuffle(units); units = units[:a.sample]
    if a.limit:
        units = units[:a.limit]
    done = {r["id"] for r in jl_read(a.out) if r.get("labels") is not None}
    todo = [u for u in units if u["id"] not in done]
    system = open(os.path.join(HERE, f"rubric_{a.pass_}.md")).read()
    schema = SCHEMAS[a.pass_]
    print(f"{a.pass_}: {len(units)} units, {len(done)} done, {len(todo)} to do, model {a.model}", flush=True)
    if a.dry:
        print(system[:1500]); print("-----"); print(todo[0]["text"][:4000]); return
    strip_env()
    lock, halt = threading.Lock(), threading.Event()
    t0 = time.time(); n = [0]

    def one(u):
        if halt.is_set():
            return
        try:
            out, usage, attempts, U = call(a.model, system, u["text"], schema)
            err = out.get("_error")
        except Exception as e:
            out, usage, attempts, U, err = {}, {}, [], {}, f"{type(e).__name__}: {e}"
        rec = {"id": u["id"], "pass": a.pass_, "model": a.model, "labels": None if err else {k: v for k, v in out.items() if k != "_error"},
               "error": err, "usage": usage, "ts": time.time()}
        with lock:
            with open(a.out, "a") as f:
                f.write(json.dumps(rec) + "\n")
            n[0] += 1
            w = (U.get("windows") or {}).get("seven_day")
            if n[0] % 25 == 0 or err:
                rate = n[0] / max(1, time.time() - t0) * 3600
                print(f"{n[0]}/{len(todo)} done, {rate:.0f}/h, week={w}, last error={err}", flush=True)
            if w is not None and w >= a.stop:
                halt.set(); print(f"STOP: weekly usage {w}", flush=True)

    with cf.ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(one, todo))
    print("finished", n[0], flush=True)


if __name__ == "__main__":
    main()
