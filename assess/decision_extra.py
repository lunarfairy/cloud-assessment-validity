"""Extended decision-model sensitivity and subgroup analyses.
(1) Construct-irrelevant bias: a 20% subgroup of students with oral (0.3, 0.5, 1.0 SD) or quiz (0.5 SD) scores shifted
    down independently of authorship; examination and false-referral rates by subgroup, for random/risk/universal.
(2) Noisy reassessment of found non-authors (SD 1 and 2 marks).
(3) Comparators: quiz alone as the mark (r(quiz, tau)), and r(mark, g), r(mark, U) for the main policies.
(4) Global sensitivity: Latin hypercube (300 points) over prevalence, rho, delta, fr, selection slope, quiz
    reliability, AI share of routes and integrity-process accuracy; paired gain in r and detection of 20% risk-
    targeted vs no defence (100 paired courses per point); partial rank correlation coefficients (PRCC).
Output: results/decision_extra.json"""
import json, os, pickle, sys
import numpy as np
from scipy.stats import qmc, rankdata
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import decision as DC

S = pickle.load(open("results/analysis_state.pkl", "rb")); P = S["P"]
KEYS = ["r_policy", "det_rate", "false_ref_rate", "r_policy_g", "r_policy_U", "r_quiz_tau", "sub_viva_rate", "nonsub_viva_rate",
        "sub_false_ref", "nonsub_false_ref", "r_auto"]


def run(**kw):
    r = DC.simulate(P, reps=400, seed=101, extra_outputs=True, **kw)
    return {k: r[k] for k in KEYS}


def prcc(X, y):
    R = np.column_stack([rankdata(c) for c in X.T]); ry = rankdata(y); out = []
    for j in range(X.shape[1]):
        Z = np.column_stack([np.ones(len(y)), np.delete(R, j, axis=1)])
        e1 = R[:, j] - Z @ np.linalg.lstsq(Z, R[:, j], rcond=None)[0]; e2 = ry - Z @ np.linalg.lstsq(Z, ry, rcond=None)[0]
        out.append(float(np.corrcoef(e1, e2)[0, 1]))
    return out


def main(n_lhs=300, R=100):
    out = {"bias": {}, "reassess": {}, "comparators": {}}
    pols = {"random20": dict(s=0.2, target="random"), "risk20": dict(s=0.2, target="risk"), "universal": dict(s=1.0, target="random")}
    for nm, kw in pols.items():
        out["comparators"][nm] = run(**kw)
        for sh in (0.3, 0.5, 1.0):
            out["bias"][f"{nm}_oral{sh}"] = run(subgroup_frac=0.2, subgroup_oral_shift=sh, **kw)
        out["bias"][f"{nm}_quiz0.5"] = run(subgroup_frac=0.2, subgroup_quiz_shift=0.5, **kw)
        for sd in (1.0, 2.0):
            out["reassess"][f"{nm}_sd{sd}"] = run(reassess_sd=sd, **kw)
    out["comparators"]["none"] = run(s=0.0)
    names = ["prev", "rho", "delta", "fr", "selection_slope", "quiz_rel", "ai_share", "process_q"]
    lo = np.array([0.10, 0.5, 0.5, 0.025, 0.0, 0.5, 0.3, 0.6]); hi = np.array([0.40, 0.8, 1.5, 0.10, 1.6, 0.9, 0.9, 1.0])
    X = qmc.scale(qmc.LatinHypercube(d=len(names), seed=11).random(n_lhs), lo, hi)
    gr, gd, base_r = [], [], []
    for i, x in enumerate(X):
        p = dict(zip(names, x)); ai = p.pop("ai_share"); rest = 1 - ai
        mix = {"ai": ai, "contract": 0.375 * rest, "copy_adapted": 0.375 * rest, "copy_naive": 0.25 * rest}
        d_r, d_d, b_r = [], [], []
        for k in range(R):
            a = DC.simulate(P, reps=1, seed=500000 + 1000 * i + k, s=0.0, mix=mix, **p)
            b = DC.simulate(P, reps=1, seed=500000 + 1000 * i + k, s=0.2, target="risk", mix=mix, **p)
            d_r.append(b["r_policy"] - a["r_policy"]); d_d.append(b["found_rate"] - a["found_rate"]); b_r.append(a["r_policy"])
        gr.append(np.nanmean(d_r)); gd.append(np.nanmean(d_d)); base_r.append(np.nanmean(b_r))
    gr, gd = np.array(gr), np.array(gd)
    out["lhs"] = {"names": names, "lo": lo.tolist(), "hi": hi.tolist(), "n": n_lhs, "reps": R,
                  "gain_r": {"mean": float(gr.mean()), "min": float(gr.min()), "p05": float(np.quantile(gr, 0.05)),
                             "median": float(np.median(gr)), "p95": float(np.quantile(gr, 0.95)), "share_positive": float(np.mean(gr > 0))},
                  "gain_det": {"mean": float(gd.mean()), "min": float(gd.min()), "p05": float(np.quantile(gd, 0.05)), "p95": float(np.quantile(gd, 0.95))},
                  "prcc_gain_r": dict(zip(names, prcc(X, gr))), "prcc_gain_det": dict(zip(names, prcc(X, gd))),
                  "points": [dict(zip(names, map(float, x)), gain_r=float(a), gain_det=float(b), r_none=float(c)) for x, a, b, c in zip(X, gr, gd, base_r)]}
    json.dump(out, open("results/decision_extra.json", "w"), indent=1)


if __name__ == "__main__":
    main(); print("written results/decision_extra.json")
