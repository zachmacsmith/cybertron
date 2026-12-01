"""Download and extract the raw archives of the original Cybertron 1 runs whose agents carried legacy temperaments.
Usage: python3 fetch.py   (writes data/<run_path>/..., and work/runs.json: the run list with coverage)"""
import json, os, tarfile, sys
import pandas as pd
from huggingface_hub import hf_hub_download
from common import DATA, WORK, REPO, REV, treatment

def main():
    cat = pd.read_parquet(hf_hub_download(REPO, "catalog.parquet", repo_type="dataset", revision=REV, local_dir=DATA))
    orig = cat[cat.parent_run_id.isna() & cat.raw.notna()]
    runs = []
    for _, r in orig.iterrows():
        ag = pd.read_parquet(hf_hub_download(REPO, r.path + "/agents.parquet", repo_type="dataset", revision=REV, local_dir=DATA))
        if not ag.personality_json.notna().any():          # no legacy trait draws: the 1984 batch (HEXACO text) and others
            continue
        tgz = hf_hub_download(REPO, r.raw, repo_type="dataset", revision=REV, local_dir=DATA)
        dest = os.path.join(DATA, "x")
        name = r.path.replace("runs/", "")
        rd = os.path.join(dest, name)
        if not os.path.exists(os.path.join(rd, "instance.json")):
            with tarfile.open(tgz) as t:
                members = [m for m in t.getmembers() if m.isfile() and not m.name.startswith("/") and ".." not in m.name]
                t.extractall(dest, members=members, filter="data")
        inst_p = os.path.join(rd, "instance.json")
        if not os.path.exists(inst_p):
            print("no instance.json:", name); continue
        inst = json.load(open(inst_p))
        tr = [treatment(a) for a in inst["agents"]]
        legacy = sum(1 for t in tr if t["honesty_shown"] not in ("no_temperament",))
        has_prompts = False
        rp = os.path.join(rd, "reasoning.jsonl")
        if os.path.exists(rp):
            with open(rp) as f:
                first = json.loads(f.readline() or "{}")
            has_prompts = bool(first.get("prompt"))
        runs.append({"run_id": r.run_id, "path": name, "dir": rd, "agents": len(inst["agents"]), "with_temperament_text": legacy,
                     "reasoning_jsonl": os.path.exists(rp), "prompts": has_prompts})
        print(f"{r.run_id:45} agents {len(inst['agents']):3} temperament text {legacy:3} prompts {has_prompts}")
    json.dump(runs, open(os.path.join(WORK, "runs.json"), "w"), indent=1)

if __name__ == "__main__":
    main()
