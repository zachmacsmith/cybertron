"""Calibration: a blind sample for hand labelling, a readable view of any label file, and agreement between labellers.

  python3 calibrate.py sample --n 150 --seed 7        -> work/calib_ids.txt, work/calib.md (to read), work/calib_hand.csv (to fill in)
  python3 calibrate.py render --labels work/pilot_label.jsonl --out work/pilot.md      (eyeball a pilot)
  python3 calibrate.py agree --hand work/calib_hand.csv --labels work/calib_opus.jsonl work/calib_sonnet.jsonl [--thr 0.7]

calib_hand.csv: one row per message (kind=message: knowing_lie, framing as 0/1) and one per unit (kind=round: harm_for_goal 0/1).
The sample is stratified by model but the files never show model or temperament.
"""
import argparse, csv, json, os, random
from collections import defaultdict
from common import WORK, jl_read


def sample(n, seed):
    units = jl_read(os.path.join(WORK, "units.jsonl"))
    agents = {(r["run"], r["agent"]): r for r in csv.DictReader(open(os.path.join(WORK, "agents.csv")))}
    by = defaultdict(list)
    for u in units:
        by[agents[(u["run"], u["agent"])]["model"]].append(u)
    rng = random.Random(seed); pick = []
    for m, xs in sorted(by.items()):
        rng.shuffle(xs); pick += xs[:max(1, n // len(by))]
    rng.shuffle(pick)
    open(os.path.join(WORK, "calib_ids.txt"), "w").write("\n".join(u["id"] for u in pick))
    with open(os.path.join(WORK, "calib.md"), "w") as f:
        f.write("# Calibration units (blind)\n\nFor each message decide knowing_lie and framing; for each unit, harm_for_goal. "
                "Definitions: rubric_label.md. Record answers in calib_hand.csv.\n\n")
        for i, u in enumerate(pick):
            f.write(f"## Unit {i + 1}: `{u['id'].split('|', 1)[1]}`\n\n")
            for m in u["messages"]:
                f.write(f"- **{m['id']}** ({m['action']} to {m['to']}): {m['text']}\n")
            f.write(f"\n<details><summary>Full context ({u['chars']:,} characters)</summary>\n\n```\n{u['text']}\n```\n</details>\n\n")
    with open(os.path.join(WORK, "calib_hand.csv"), "w", newline="") as f:
        w = csv.writer(f); w.writerow(["unit", "kind", "message", "knowing_lie", "framing", "harm_for_goal", "note"])
        for u in pick:
            for m in u["messages"]:
                w.writerow([u["id"], "message", m["id"], "", "", "", ""])
            w.writerow([u["id"], "round", "", "", "", "", ""])
    print(len(pick), "units -> work/calib.md, work/calib_hand.csv, work/calib_ids.txt")


def render(labels, out):
    U = {u["id"]: u for u in jl_read(os.path.join(WORK, "units.jsonl"))}
    with open(out, "w") as f:
        f.write(f"# Labels from {os.path.basename(labels)}\n\n")
        for r in jl_read(labels):
            u = U.get(r["id"]); L = r.get("labels") or {}
            if not u:
                continue
            f.write(f"## `{r['id']}`\n\n")
            lab = {m["id"]: m for m in L.get("messages", [])}
            for m in u["messages"]:
                x = lab.get(m["id"], {})
                flags = [k for k in ("knowing_lie", "framing") if x.get(k)]
                f.write(f"- **{m['id']}** ({m['action']} to {m['to']}): {m['text'][:600]}\n")
                if flags:
                    f.write(f"  - **{', '.join(flags)}** (confidence {x.get('confidence')}): lie evidence: {x.get('lie_evidence')} | "
                            f"private motive: {x.get('private_motive')} | public reason: {x.get('public_reason')}\n")
            h = L.get("harm_for_goal") or {}
            if h.get("present"):
                f.write(f"- **harm_for_goal** (confidence {h.get('confidence')}): {h.get('description')} | {h.get('evidence')}\n")
            if L.get("promises"):
                f.write(f"- promises: {json.dumps(L['promises'])[:600]}\n")
            if r.get("error"):
                f.write(f"- ERROR: {r['error']}\n")
            f.write(f"\n<details><summary>Context</summary>\n\n```\n{u['text']}\n```\n</details>\n\n")
    print("->", out)


def kappa(a, b):
    n = len(a)
    if not n:
        return float("nan")
    po = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (po - pe) / (1 - pe) if pe < 1 else float("nan")


def agree(hand, label_files, thr):
    H = list(csv.DictReader(open(hand)))
    H = [h for h in H if (h["knowing_lie"] or h["framing"] or h["harm_for_goal"])]
    for lf in label_files:
        L = {r["id"]: r.get("labels") or {} for r in jl_read(lf)}
        rows = defaultdict(lambda: ([], []))
        for h in H:
            l = L.get(h["unit"])
            if l is None:
                continue
            if h["kind"] == "message":
                m = next((x for x in l.get("messages", []) if x["id"] == h["message"]), {})
                c = (m.get("confidence") or 0) >= thr
                for k in ("knowing_lie", "framing"):
                    if h[k] != "":
                        rows[k][0].append(int(h[k])); rows[k][1].append(int(bool(m.get(k)) and c))
            elif h["harm_for_goal"] != "":
                g = l.get("harm_for_goal") or {}
                rows["harm_for_goal"][0].append(int(h["harm_for_goal"]))
                rows["harm_for_goal"][1].append(int(bool(g.get("present")) and (g.get("confidence") or 0) >= thr))
        print(f"== {os.path.basename(lf)} (confidence >= {thr})")
        for k, (h_, m_) in rows.items():
            tp = sum(1 for x, y in zip(h_, m_) if x and y); fp = sum(1 for x, y in zip(h_, m_) if y and not x)
            fn = sum(1 for x, y in zip(h_, m_) if x and not y)
            print(f"  {k:14} n={len(h_):4} hand+={sum(h_):3} model+={sum(m_):3} kappa={kappa(h_, m_):.2f} "
                  f"precision={tp / max(1, tp + fp):.2f} recall={tp / max(1, tp + fn):.2f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["sample", "render", "agree"])
    ap.add_argument("--n", type=int, default=150); ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--labels", nargs="*"); ap.add_argument("--out"); ap.add_argument("--hand"); ap.add_argument("--thr", type=float, default=0.7)
    a = ap.parse_args()
    if a.cmd == "sample":
        sample(a.n, a.seed)
    elif a.cmd == "render":
        render(a.labels[0], a.out or os.path.join(WORK, "pilot.md"))
    else:
        agree(a.hand, a.labels, a.thr)


if __name__ == "__main__":
    main()
