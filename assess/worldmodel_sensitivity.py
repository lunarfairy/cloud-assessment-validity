"""World-model constant sensitivity analysis. Re-runs the emulated probes on stored snapshots (bound corpus,
probe version 2 run with SAVE_SNAPSHOT=1; LLM templates from the evaluation records) under perturbed constants:
per-instance request capacity x0.75 / x1.25, instance launch lag 1 / 3 / 4 min (default 2), application boot time
60 / 180 s (default 90; enters the R3 grace-period comparison), and the R4 tolerance of 4 / 8 hot minutes (default 6).
Reports, per setting and criterion, the number of verdicts that change and the agreement with label truth.
Output: results/worldmodel_sensitivity.json"""
import glob, json, os, pickle, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PROBE_VERSION", "2")
import spec, live


def load_snaps():
    S = {}
    for f in glob.glob("results/live3/live_*.jsonl"):
        for line in open(f):
            x = json.loads(line)
            if not x["id"].startswith("n") and "snapshot" in x:
                S[x["id"]] = x["snapshot"]
    subs = {os.path.basename(f)[:-5]: json.load(open(f)) for f in glob.glob("corpus/json/*.json")}
    truth = {k: spec.truth_from_defects(set(subs[k]["defects"])) for k in S if subs[k]["scenario"] != "copy_naive"}
    S = {k: v for k, v in S.items() if k in truth}
    E = pickle.load(open("results/llm/eval_r0_r1_r2_probev2.pkl", "rb"))
    L = {r["sid"]: r["snapshot"] for t in ("E0", "E1", "E2") for r in E[t]
         if r.get("real_deployable") and r.get("snapshot") is not None and not r.get("carried_forward")}
    return S, truth, L


def run(S, cap=1.0, boot_min=2, boot_s=90, tol=6):
    W = live.World
    orig_cap, orig_ramp, orig_boot = W.capacity_per_instance, W.cpu_stress_ramp, spec.APP_BOOT_SECONDS
    W.capacity_per_instance = lambda self: orig_cap(self) * cap
    W.cpu_stress_ramp = lambda self, **kw: orig_ramp(self, **{**kw, "boot_min": boot_min})
    spec.APP_BOOT_SECONDS = boot_s
    try:
        out = {}
        for k, s in S.items():
            v0, e0 = live.probes(s, isolate=False); v1, e1 = live.probes(s, isolate=True)
            v0["R4"] = int(e0["hot_minutes"] <= tol); v1["R4"] = int(e1["hot_minutes"] <= tol)
            out[k] = (v0, v1)
        return out
    finally:
        W.capacity_per_instance, W.cpu_stress_ramp, spec.APP_BOOT_SECONDS = orig_cap, orig_ramp, orig_boot


def main():
    S, truth, L = load_snaps()
    settings = {"default": {}, "cap0.75": {"cap": 0.75}, "cap1.25": {"cap": 1.25}, "lag1": {"boot_min": 1},
                "lag3": {"boot_min": 3}, "lag4": {"boot_min": 4}, "boot60": {"boot_s": 60}, "boot180": {"boot_s": 180},
                "tol4": {"tol": 4}, "tol8": {"tol": 8}}
    base_c, base_l = run(S), run(L)
    res = {"n_corpus": len(S), "n_llm": len(L), "settings": {}}
    for nm, kw in settings.items():
        rc, rl = run(S, **kw), run(L, **kw)
        d = {}
        for crit in ("F2", "R3", "R4"):
            for j, mode in ((0, "e2e"), (1, "iso")):
                ch_c = sum(rc[k][j][crit] != base_c[k][j][crit] for k in S)
                ch_l = sum(rl[k][j][crit] != base_l[k][j][crit] for k in L)
                agree = sum(rc[k][j][crit] == truth[k][crit] for k in S) / len(S)
                d[f"{crit}_{mode}"] = {"changed_corpus": int(ch_c), "changed_llm": int(ch_l), "agree_label_truth_corpus": agree}
        res["settings"][nm] = d
    json.dump(res, open("results/worldmodel_sensitivity.json", "w"), indent=1)
    return res


if __name__ == "__main__":
    r = main(); print(r["n_corpus"], r["n_llm"])
    for nm, d in r["settings"].items():
        print(nm, {k: (v["changed_corpus"], v["changed_llm"], round(v["agree_label_truth_corpus"], 3)) for k, v in d.items() if k.endswith("iso") or k == "R4_e2e"})
