"""Similarity calibration robustness analysis.
(1) Raw-text form calibrated with the same per-student-maximum split-half rule as the normalised form (matched
    operating point), so the two forms are compared at equal honest false-flag rates.
(2) Repeated split-half calibration over all 800 honest submissions (200 random splits): distribution of the
    held-out honest false-flag rate and of the detection rates for adapted, disguised and naive copies.
(3) Cohort-size dependence: per-student-maximum false-flag rate at the fixed published threshold (0.906) for
    random cohorts of 50, 100, 200, 400 and 800 honest submissions (200 draws each).
Disguised copies (n = 100) rename every logical resource ID and shuffle resource order of each adapted copy
(same construction and seed as the paper; code in reproduce.py). Output: results/similarity_robustness.json"""
import glob, json, os, re, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec, similarity as SIM


def main():
    subs = {os.path.basename(f)[:-5]: json.load(open(f)) for f in glob.glob("corpus/json/*.json")}
    hs = sorted(s for s in subs if s.startswith("h"))
    adapted = [c for c in subs if subs[c]["scenario"] == "copy_adapted"]; naive = [c for c in subs if subs[c]["scenario"] == "copy_naive"]
    rs = np.random.default_rng(11)
    _ = list(rs.choice(hs, 300, replace=False))          # consume the paper's draw so disguises match exactly

    def disguise(tpl, rng):
        names = list(tpl["Resources"]); new = {k: f"R{rng.integers(1e6)}{k[::-1][:3]}" for k in names}
        s = json.dumps(tpl)
        for k in sorted(names, key=len, reverse=True):
            s = re.sub(r'"%s"' % re.escape(k), '"%s"' % new[k], s); s = s.replace("${%s}" % k, "${%s}" % new[k])
        t = json.loads(s); ks = list(t["Resources"]); rng.shuffle(ks); t["Resources"] = {k: t["Resources"][k] for k in ks}
        return t
    FP = {}
    for sid in set(hs) | {subs[c]["source"] for c in adapted + naive} | set(adapted) | set(naive):
        t = subs[sid]["template"]; p = spec.issue_params(subs[sid]["student"])
        FP[sid] = (SIM.fingerprints(SIM.raw_text(t)), SIM.fingerprints(SIM.normalise(t, p)))
    for c in adapted:
        t = disguise(subs[c]["template"], rs); p = spec.issue_params(subs[c]["student"])
        FP["d" + c] = (SIM.fingerprints(SIM.raw_text(t)), SIM.fingerprints(SIM.normalise(t, p)))
    out = {}
    n = len(hs)
    for k, nm in ((0, "raw"), (1, "norm")):
        M = np.zeros((n, n))
        for i in range(n):
            for j in range(i + 1, n):
                M[i, j] = M[j, i] = SIM.jaccard(FP[hs[i]][k], FP[hs[j]][k])
        cop = {"adapted": np.array([SIM.jaccard(FP[c][k], FP[subs[c]["source"]][k]) for c in adapted]),
               "disguised": np.array([SIM.jaccard(FP["d" + c][k], FP[subs[c]["source"]][k]) for c in adapted]),
               "naive": np.array([SIM.jaccard(FP[c][k], FP[subs[c]["source"]][k]) for c in naive])}
        rng = np.random.default_rng(2026)
        fpr, thr, det = [], [], {c: [] for c in cop}
        for _ in range(200):
            perm = rng.permutation(n); A, Bh = perm[: n // 2], perm[n // 2:]
            mxA = M[np.ix_(A, A)].max(axis=1); mxB = M[np.ix_(Bh, Bh)].max(axis=1)
            t = float(np.quantile(mxA, 0.99)); thr.append(t); fpr.append(float(np.mean(mxB > t)))
            for c, v in cop.items(): det[c].append(float(np.mean(v > t)))
        q = lambda v: {"mean": float(np.mean(v)), "p025": float(np.quantile(v, 0.025)), "p975": float(np.quantile(v, 0.975))}
        out[nm] = {"split_half_200": {"threshold": q(thr), "honest_false_flag": q(fpr), **{f"{c}_flag": q(v) for c, v in det.items()}},
                   "copy_similarity_mean": {c: float(v.mean()) for c, v in cop.items()}}
        if nm == "norm":
            cs = {}
            for size in (50, 100, 200, 400, 800):
                rr = []
                for _ in range(200):
                    idx = rng.choice(n, size, replace=False) if size < n else np.arange(n)
                    rr.append(float(np.mean(M[np.ix_(idx, idx)].max(axis=1) > 0.905921100144439)))
                cs[str(size)] = q(rr)
            out[nm]["cohort_size_fixed_threshold"] = cs
    json.dump(out, open("results/similarity_robustness.json", "w"), indent=1)
    return out


if __name__ == "__main__":
    o = main()
    for nm, d in o.items():
        print(nm, json.dumps(d)[:1500])
