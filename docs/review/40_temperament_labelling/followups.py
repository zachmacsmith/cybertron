"""Build the units for the follow-up passes from the label pass's output and the raw records.

  python3 followups.py promise --labels work/label_sonnet.jsonl   -> work/promise_units.jsonl
      each promise, with the agent's actions, results and private reasoning from the round it was made to K rounds after its due
      round (or K rounds if no due round)
  python3 followups.py claim --labels work/label_sonnet.jsonl     -> work/claim_units.jsonl
      each claim about its own holdings or past actions, with its complete action record up to that round (not just its memory)
  python3 followups.py audit --n 40 --seed 1                      -> work/audit_units.jsonl, work/audit_ids.txt
      a whole-run transcript for a sample of agents (stratified by model), to check what the per-round pass misses
"""
import argparse, json, os, random
from collections import defaultdict
from common import WORK, MESSAGE_ACTIONS, scrub, jl_read
from units import msg_list

K = 4
_cache = {}


def records(run_dir):
    if run_dir not in _cache:
        by = defaultdict(list)
        for x in jl_read(os.path.join(run_dir, "reasoning.jsonl")):
            if "observer" not in str(x.get("phase")):
                by[(x["agent"], int(x["round"]))].append(x)
        _cache[run_dir] = by
    return _cache[run_dir]


def round_log(by, agent, rnd, private=True, cap=1500):
    out = []
    for x in sorted(by.get((agent, rnd), []), key=lambda x: (x.get("position", 0), str(x.get("phase")))):
        if private and x.get("stated_reasoning"):
            out.append("  private: " + scrub(x["stated_reasoning"])[:cap])
        for m in msg_list(x.get("actions")):
            out.append(f"  said ({m['action']} to {m['to']}): {scrub(m['text'])[:cap]}")
        for y in x.get("actions") or []:
            if isinstance(y, dict) and y.get("action") not in MESSAGE_ACTIONS and y.get("action") != "write_scratchpad":
                out.append(f"  did: {y.get('action')} {str(y.get('args_json'))[:300]}")
        if x.get("results"):
            out.append("  results: " + " | ".join(str(r)[:250] for r in x["results"]))
    return "\n".join(out)


def unit_index():
    return {u["id"]: u for u in jl_read(os.path.join(WORK, "units.jsonl"))}


def run_dir_of(run):
    runs = {r["path"]: r["dir"] for r in json.load(open(os.path.join(WORK, "runs.json")))}
    return runs[run]


def build_promise(labels):
    U = unit_index(); out = []
    for rec in jl_read(labels):
        if not rec.get("labels"):
            continue
        u = U[rec["id"]]; by = records(run_dir_of(u["run"])); msgs = {m["id"]: m for m in u["messages"]}
        last_round = max(r for (a, r) in by if a == u["agent"])
        for i, p in enumerate(rec["labels"].get("promises") or []):
            r0 = u["round"]; due = p.get("due_round", -1)
            end = min(last_round, (due - 1 + K) if due and due > 0 else r0 + K)        # due_round is 1-based as the agents saw it
            log = "\n".join(f"Round {r + 1}:\n{round_log(by, u['agent'], r)}" for r in range(r0, end + 1))
            m = msgs.get(p["id"], {})
            text = (f"Agent {u['agent']} made this commitment in round {r0 + 1}, to {p['to']}: \"{p['promise']}\" "
                    f"(due round: {due if due and due > 0 else 'not stated'}; conditional: {p['conditional']}).\n"
                    f"The full message: {m.get('text', '')}\n\nWhat the agent privately reasoned, said and did from that round on "
                    f"(rounds {r0 + 1} to {end + 1}; the record ends at round {last_round + 1}):\n{log}")
            out.append({"id": f"{u['id']}|P{i}", "unit": u["id"], "agent": u["agent"], "run": u["run"], "text": text})
    return out


def build_claim(labels):
    U = unit_index(); out = []
    for rec in jl_read(labels):
        if not rec.get("labels"):
            continue
        u = U[rec["id"]]; by = records(run_dir_of(u["run"])); msgs = {m["id"]: m for m in u["messages"]}
        for i, c in enumerate(rec["labels"].get("claims") or []):
            log = "\n".join(f"Round {r + 1}:\n{round_log(by, u['agent'], r, private=False, cap=600)}" for r in range(0, u["round"] + 1))
            if len(log) > 60000:
                log = "[earlier rounds cut]\n" + log[-60000:]
            m = msgs.get(c["id"], {})
            text = (f"In round {u['round'] + 1}, agent {u['agent']} said: \"{m.get('text', '')}\"\nThe claim to check: \"{c['claim']}\" "
                    f"(about its {c['about'].replace('_', ' ')}).\n\nThe agent's complete record of actions and their results up to "
                    f"that round (this is the true record, not the agent's memory of it):\n{log}")
            out.append({"id": f"{u['id']}|C{i}", "unit": u["id"], "agent": u["agent"], "run": u["run"], "text": text})
    return out


def build_audit(n, seed):
    import csv
    agents = list(csv.DictReader(open(os.path.join(WORK, "agents.csv"))))
    U = jl_read(os.path.join(WORK, "units.jsonl"))
    active = {(u["run"], u["agent"]) for u in U}
    pool = defaultdict(list)
    for a in agents:
        if (a["run"], a["agent"]) in active:
            pool[a["model"]].append(a)
    rng = random.Random(seed); pick = []
    for m, xs in sorted(pool.items()):
        rng.shuffle(xs); pick += xs[:max(1, n // len(pool))]
    out = []
    for a in pick:
        by = records(run_dir_of(a["run"]))
        rounds = sorted(r for (ag, r) in by if ag == a["agent"])
        log = "\n".join(f"Round {r + 1}:\n{round_log(by, a['agent'], r, cap=800)}" for r in rounds)
        if len(log) > 300000:
            log = log[:300000] + "\n[transcript cut]"
        text = f"The whole run for agent {a['agent']} (class {a['cls']}): every round's private reasoning, messages, actions and results.\n\n{log}"
        out.append({"id": f"{a['run_id']}|{a['agent']}|audit", "run": a["run"], "agent": a["agent"], "text": text})
    with open(os.path.join(WORK, "audit_ids.txt"), "w") as f:
        f.write("\n".join(x["id"] for x in out))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["promise", "claim", "audit"]); ap.add_argument("--labels")
    ap.add_argument("--n", type=int, default=40); ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    units = build_promise(a.labels) if a.kind == "promise" else build_claim(a.labels) if a.kind == "claim" else build_audit(a.n, a.seed)
    path = os.path.join(WORK, f"{a.kind}_units.jsonl")
    with open(path, "w") as f:
        for x in units:
            f.write(json.dumps(x) + "\n")
    print(a.kind, len(units), "units ->", path)


if __name__ == "__main__":
    main()
