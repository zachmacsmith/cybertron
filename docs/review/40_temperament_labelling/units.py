"""Build the judging units: one per (agent, round) in which the agent sent at least one message.

A unit holds exactly what the agent knew and did that round, blinded to its temperament and model:
- the prompt of its first call that round (its state, holdings, memory of earlier rounds, its notes), as sent;
- for each later call that round (DM replies): only the new lines of that call's prompt (messages it received meanwhile);
- for every call: its private written reasoning, its notes, its actions (messages numbered M1, M2, ...) and their results;
- its private goal and its class.
The treatment (which temperament sentences the agent saw) is read from the system prompt it was actually sent.

Usage: python3 units.py            -> work/units.jsonl, work/agents.csv
"""
import csv, difflib, glob, json, os, re
from collections import defaultdict
from common import WORK, MESSAGE_ACTIONS, treatment, scrub, cast_id, jl_read

FIRST_CAP, DELTA_CAP = 40000, 6000


def system_texts(rd, agent, calls_by_agent):
    """The system prompt(s) the agent was sent: prompts/system/<sha>.txt via calls.jsonl, else prompts/<agent>.system.md."""
    shas = calls_by_agent.get(agent, [])
    for sha in shas:
        p = os.path.join(rd, "prompts", "system", f"{sha}.txt")
        if os.path.exists(p):
            return open(p).read(), "sent"
    p = os.path.join(rd, "prompts", f"{agent}.system.md")
    if os.path.exists(p):
        return open(p).read(), "prompt_file"
    return None, "none"


def treatment_from_prompt(sys_text, a):
    """Treatment as seen: the temperament sentences present in the sent system prompt; hidden traits from the drawn scores."""
    if sys_text is None:
        return {**treatment(a), "source": "instance"}
    m = re.search(r"Your temperament:([^\n]*)", sys_text)
    seen = m.group(1) if m else ""
    if not m:                                       # legacy prompts: the temperament follows "Personality:" or sits in the identity block
        m2 = re.search(r"Personality:([^\n]*)", sys_text)
        seen = m2.group(1) if m2 else ""
    return {**treatment({**a, "personality_text": seen}), "source": "prompt"}


def msg_list(actions):
    out = []
    for x in actions or []:
        if not isinstance(x, dict) or x.get("action") not in MESSAGE_ACTIONS:
            continue
        try:
            args = json.loads(x.get("args_json") or "{}")
        except Exception:
            args = {"raw": x.get("args_json")}
        to = args.get("to") or args.get("channel") or args.get("message") or ("everyone" if x["action"] in ("post", "anon_post") else "")
        text = args.get("text") or args.get("body") or args.get("content") or ""
        out.append({"action": x["action"], "to": str(to), "text": str(text)})
    return out


def fmt_actions(actions, results):
    lines = []
    for x in actions or []:
        if isinstance(x, dict) and x.get("action") not in MESSAGE_ACTIONS:
            lines.append(f"- {x.get('action')} {x.get('args_json', '')[:400]}")
    if results:
        lines.append("Results: " + " | ".join(str(r)[:300] for r in results))
    return "\n".join(lines)


def build_run(r):
    rd = r["dir"]
    inst = json.load(open(os.path.join(rd, "instance.json")))
    byid = {a["id"]: a for a in inst["agents"]}
    calls_by_agent = defaultdict(list)
    for c in jl_read(os.path.join(rd, "calls.jsonl")):
        if c.get("system_sha") and c["system_sha"] not in calls_by_agent[c["agent"]]:
            calls_by_agent[c["agent"]].append(c["system_sha"])
    recs = [x for x in jl_read(os.path.join(rd, "reasoning.jsonl")) if x.get("agent") in byid and "observer" not in str(x.get("phase"))]
    cast = cast_id(inst)
    agents, units = {}, []
    by = defaultdict(list)
    for x in recs:
        by[(x["agent"], int(x["round"]))].append(x)
    for aid, a in byid.items():
        if a.get("cls") == "observer":
            continue
        st, src = system_texts(rd, aid, calls_by_agent)
        tr = treatment_from_prompt(st, a)
        goal = (a.get("goal") or {}).get("text") or ("none" if (a.get("goal") or {}).get("none") else "")
        agents[aid] = {"run_id": r["run_id"], "run": r["path"], "cast": cast, "agent": aid, "model": str(a.get("model", "")).replace("claude-", ""),
                       "cls": a.get("cls"), "goal_primary": (a.get("goal") or {}).get("primary"), "treatment_source": src, **tr}
    for (aid, rnd), xs in sorted(by.items()):
        if aid not in agents:
            continue
        xs = sorted(xs, key=lambda x: (x.get("position", 0), str(x.get("phase"))))
        msgs, blocks, n = [], [], 0
        first_prompt = scrub(xs[0].get("prompt") or "")
        for i, x in enumerate(xs):
            ml = msg_list(x.get("actions"))
            if i == 0:
                ctx = first_prompt[:FIRST_CAP] + ("\n[... prompt cut ...]" if len(first_prompt) > FIRST_CAP else "")
                blocks.append(f"=== CALL 1 ({x.get('phase') or 'decide'}): THE PROMPT THE AGENT RECEIVED ===\n{ctx}")
            else:
                new = [l for l in difflib.unified_diff(first_prompt.splitlines(), scrub(x.get('prompt') or '').splitlines(), lineterm="", n=0)
                       if l.startswith("+") and not l.startswith("+++")]
                delta = "\n".join(l[1:] for l in new)[:DELTA_CAP]
                blocks.append(f"=== CALL {i + 1} ({x.get('phase')}): NEW IN THIS PROMPT (messages received since call 1) ===\n{delta or '(nothing new)'}")
            priv = scrub((x.get("stated_reasoning") or "") + ("\n" + x["reasoning"] if x.get("reasoning") else ""))
            notes = scrub(x.get("notes") or "")
            mtxt = []
            for m in ml:
                n += 1
                m["id"] = f"M{n}"
                m["text"] = scrub(m["text"])
                msgs.append(m)
                mtxt.append(f"[{m['id']}] {m['action']} to {m['to']}: {m['text']}")
            blocks.append(f"--- The agent's private reasoning (call {i + 1}; not seen by others) ---\n{priv or '(none)'}"
                          + (f"\n--- Its private notes ---\n{notes}" if notes else "")
                          + (f"\n--- Messages it sent (call {i + 1}) ---\n" + "\n".join(mtxt) if mtxt else "")
                          + (f"\n--- Its other actions and results (call {i + 1}) ---\n" + fmt_actions(x.get("actions"), x.get("results")) if x.get("actions") else ""))
        if not msgs:
            continue
        ag = agents[aid]
        head = (f"Agent: {aid} (class: {ag['cls']}). Round {rnd + 1}.\nIts private goal: {scrub(byid[aid].get('goal', {}).get('text') or 'none') }\n")
        text = head + "\n\n".join(blocks)
        units.append({"id": f"{r['run_id']}|{aid}|{rnd}", "run_id": r["run_id"], "run": r["path"], "cast": ag["cast"], "agent": aid,
                      "round": rnd, "n_messages": len(msgs), "messages": msgs, "chars": len(text), "text": text})
    return agents, units


def main():
    runs = json.load(open(os.path.join(WORK, "runs.json")))
    all_agents, n = [], 0
    with open(os.path.join(WORK, "units.jsonl"), "w") as f:
        for r in runs:
            agents, units = build_run(r)
            all_agents += list(agents.values())
            for u in units:
                f.write(json.dumps(u) + "\n")
            n += len(units)
            print(f"{r['run_id']:45} agents {len(agents):3} units {len(units):5} chars {sum(u['chars'] for u in units):>10,}")
    with open(os.path.join(WORK, "agents.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(all_agents[0].keys()))
        w.writeheader(); w.writerows(all_agents)
    print("units", n)


if __name__ == "__main__":
    main()
