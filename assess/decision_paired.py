"""Paired (common-random-numbers) comparison of defence policies on identical simulated courses.
For each replicate course, the cohort, non-author status, routes and submitted work are drawn once (same seed) and
three policies are applied: L1-L3 with no oral defence, + 20% random, + 20% risk-targeted. The per-course gain in
corr(mark, tau) and in detection is summarised (median and 2.5-97.5 percentiles; share of courses with a gain),
at the base case and under each one-way sensitivity setting. Output: results/decision_paired.json
"""
import json, os, pickle, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import decision as DC

S = pickle.load(open("results/analysis_state.pkl", "rb"))
P = S["P"]; P_best = dict(P, sub_ai=S["P_ai_best"])
BASE = dict(prev=0.25, rho=0.6, delta=1.0, fr=0.05, selection_slope=0.8, quiz_rel=0.7, N=300)
POL = {"none": dict(s=0.0, target="random"), "random20": dict(s=0.2, target="random"), "risk20": dict(s=0.2, target="risk")}


def paired(PP, reps=400, seed0=900000, **kw):
    vals = {p: {"r": [], "det": [], "fr": []} for p in POL}
    for k in range(reps):
        for p, pk in POL.items():
            r = DC.simulate(PP, reps=1, seed=seed0 + k, **{**kw, **pk})
            vals[p]["r"].append(r["r_policy"]); vals[p]["det"].append(r["found_rate"]); vals[p]["fr"].append(r["false_ref_rate"])
    out = {p: {m: float(np.nanmean(v)) for m, v in d.items()} for p, d in vals.items()}
    for p in ("random20", "risk20"):
        for m in ("r", "det"):
            g = np.array(vals[p][m]) - np.array(vals["none"][m])
            out[f"gain_{p}_{m}"] = {"mean": float(np.nanmean(g)), "median": float(np.nanmedian(g)),
                                    "p025": float(np.nanquantile(g, 0.025)), "p975": float(np.nanquantile(g, 0.975)),
                                    "share_positive": float(np.nanmean(g > 0))}
    g = np.array(vals["risk20"]["r"]) - np.array(vals["random20"]["r"])
    out["gain_risk_vs_random_r"] = {"mean": float(np.nanmean(g)), "p025": float(np.nanquantile(g, 0.025)),
                                    "p975": float(np.nanquantile(g, 0.975)), "share_positive": float(np.nanmean(g > 0))}
    return out


def main():
    res = {"base": paired(P, **BASE), "sensitivity": {}}
    grid = {"process_q": [0.8, 0.6], "process_fs": [0.05], "fr": [0.025, 0.10], "selection_slope": [0.0, 1.6],
            "quiz_rel": [0.5, 0.9], "N": [100, 700], "prev": [0.10, 0.40], "rho": [0.5, 0.8], "delta": [0.5, 1.5]}
    for par, vs in grid.items():
        for v in vs:
            kw = dict(BASE); kw[par] = v
            res["sensitivity"][f"{par}={v}"] = paired(P, **kw)
    for nm, mx in {"ai30": {"ai": 0.3, "contract": 0.2, "copy_adapted": 0.3, "copy_naive": 0.2},
                   "ai90": {"ai": 0.9, "contract": 0.05, "copy_adapted": 0.03, "copy_naive": 0.02}}.items():
        res["sensitivity"][f"mix={nm}"] = paired(P, mix=mx, **BASE)
    res["sensitivity"]["ai_pool=best_of_rounds"] = paired(P_best, **BASE)
    json.dump(res, open("results/decision_paired.json", "w"), indent=1)


if __name__ == "__main__":
    main(); print("written results/decision_paired.json")
