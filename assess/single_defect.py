"""Single-defect validation of the course policy pack and live probing layer.
Builds 300 templates: each of the 29 defect types injected alone into 10 students' otherwise defect-free work,
plus 10 defect-free references (students 5000-5299, seed 20261111). Step 1 (this script, "build") writes
corpus_single/json; the live layer is then run with run_live.py shards; step 2 ("score") scores pack v2 with and
without the parameter file, joins live verdicts and writes results/single_defect.csv and results/single_defect.json.
"""
import collections, glob, json, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec, generator, static, build_corpus

ROOT = "corpus_single"


def build(seed=20261111):
    os.makedirs(f"{ROOT}/json", exist_ok=True); os.makedirs(f"{ROOT}/yaml", exist_ok=True)
    rng = random.Random(seed); k = 0
    plan = [(d, j) for d in spec.DEFECT_IDS for j in range(10)] + [(None, j) for j in range(10)]
    for d, j in plan:
        stu = 5000 + k; k += 1
        p = spec.issue_params(stu)
        dset = {d} if d else set()
        sub = generator.build_submission(p, dset, random.Random(rng.randrange(10 ** 9)))
        sid = f"sd_{d or 'REF'}_{j}"
        build_corpus.save_sub(ROOT, sid, sub, {"scenario": "single_defect", "student": stu, "source": None,
                                               "defects": sorted(dset)})
    return k


def score(live_dir="results/live_single"):
    LV = {}
    for f in glob.glob(f"{live_dir}/*.jsonl"):
        for line in open(f):
            r = json.loads(line); LV[r["id"]] = r
    rows = []
    for f in sorted(glob.glob(f"{ROOT}/json/*.json")):
        rec = json.load(open(f)); p = spec.issue_params(rec["student"])
        d = rec["defects"][0] if rec["defects"] else None
        truth = spec.truth_from_defects(set(rec["defects"]))
        PT = static.evaluate(rec["template"], p, rec["deploy_params"], use_params=False)
        PP = static.evaluate(rec["template"], p, rec["deploy_params"], use_params=True)
        lv = LV.get(rec["id"], {})
        row = {"id": rec["id"], "defect": d or "REF", "criterion": spec.CRIT_OF[d] if d else "",
               "visibility": spec.VIS_OF[d] if d else "", "deploy": lv.get("deploy")}
        for L, V in (("pack_t", PT), ("pack_p", PP), ("live_e2e", lv.get("e2e", {})), ("live_iso", lv.get("iso", {}))):
            if d:
                c = spec.CRIT_OF[d]
                row[L + "_detect"] = (int(V[c] == 0) if c in V else None)
            row[L + "_false_fails"] = sum(1 for c, v in V.items() if truth.get(c) == 1 and v == 0)
            row[L + "_false_fail_crit"] = " ".join(sorted(c for c, v in V.items() if truth.get(c) == 1 and v == 0))
        rows.append(row)
    import pandas as pd
    df = pd.DataFrame(rows); df.to_csv("results/single_defect.csv", index=False)
    D = df[df.defect != "REF"]
    out = {"n_templates": len(df), "n_deployed": int((df.deploy == "CREATE_COMPLETE").sum()),
           "per_defect": {}, "by_visibility": {}, "reference_false_fails": {}}
    for d, g in D.groupby("defect"):
        out["per_defect"][d] = {"criterion": g.criterion.iloc[0], "visibility": g.visibility.iloc[0], "n": len(g),
                                **{L: (None if g[L + "_detect"].isna().all() else float(g[L + "_detect"].mean()))
                                   for L in ("pack_t", "pack_p", "live_e2e", "live_iso")},
                                **{L + "_false_fails": int(g[L + "_false_fails"].sum()) for L in ("pack_p", "live_e2e", "live_iso")}}
    for v, g in D.groupby("visibility"):
        out["by_visibility"][v] = {L: float(g[L + "_detect"].fillna(0).mean()) for L in ("pack_t", "pack_p", "live_e2e", "live_iso")}
    R = df[df.defect == "REF"]
    out["reference_false_fails"] = {L: int(R[L + "_false_fails"].sum()) for L in ("pack_t", "pack_p", "live_e2e", "live_iso")}
    json.dump(out, open("results/single_defect.json", "w"), indent=1)
    return out


if __name__ == "__main__":
    if sys.argv[1] == "build":
        print(build())
    else:
        o = score(); print(json.dumps(o["by_visibility"]), o["n_deployed"], o["reference_false_fails"])
