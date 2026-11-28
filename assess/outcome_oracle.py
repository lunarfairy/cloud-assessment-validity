"""Outcome-compliance oracle analysis.
Label oracle (primary): a criterion is violated iff a defect mapped to it is present (criterion-local attribution).
Outcome oracle: a criterion is violated iff its stated outcome fails in the deployed system, i.e. the label set plus
the deterministic downstream cascade of each present defect, measured on the 300 single-defect templates
(results/single_defect.csv; every cascade was identical across its 10 replicates). Scores the bound corpus.
Output: results/outcome_oracle.json"""
import collections, json, os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec
import analyse_scoring as AS


def main():
    sd = pd.read_csv("results/single_defect.csv"); sd = sd[sd.defect != "REF"]
    casc = {}
    for d, g in sd.groupby("defect"):
        sets = {tuple(sorted(str(s).split())) if isinstance(s, str) and s else () for s in g.live_e2e_false_fail_crit}
        assert len(sets) == 1, d
        casc[d] = list(next(iter(sets)))
    rows, _ = AS.run(); rows = [r for r in rows if r["scenario"] != "copy_naive"]
    out = {"cascade_map": {d: c for d, c in casc.items() if c}, "layers": {}}
    for r in rows:
        bad = {spec.CRIT_OF[d] for d in r["defects"]} | {c for d in r["defects"] for c in casc.get(d, [])}
        r["truth_outcome"] = {c: int(c not in bad) for c in spec.CRIT_IDS}
    for L in ("PACK_P", "L2_E2E", "L2_ISO"):
        res = {}
        for tk in ("truth", "truth_outcome"):
            n_met = n_ff = n_v = n_det = agree = tot = 0
            for r in rows:
                for c, v in r[L].items():
                    t = r[tk][c]; tot += 1; agree += int(v == t)
                    if t == 1: n_met += 1; n_ff += int(v == 0)
                    else: n_v += 1; n_det += int(v == 0)
            T = np.array([sum(r[tk].values()) for r in rows]); S = np.array([sum(r[L].values()) for r in rows])
            res[tk] = {"criterion_agreement": agree / tot, "false_fail_rate": n_ff / n_met, "sensitivity": n_det / n_v,
                       "r": float(np.corrcoef(S, T)[0, 1]), "exact": float(np.mean(S == T)), "bias": float(np.mean(S - T))}
        out["layers"][L] = res
    out["n_criteria_label_violated"] = int(sum(16 - sum(r["truth"].values()) for r in rows))
    out["n_criteria_outcome_violated"] = int(sum(16 - sum(r["truth_outcome"].values()) for r in rows))
    json.dump(out, open("results/outcome_oracle.json", "w"), indent=1)
    return out


if __name__ == "__main__":
    o = main(); print(json.dumps({k: v for k, v in o.items() if k != "layers"}))
    for L, d in o["layers"].items(): print(L, {t: {m: round(x, 3) for m, x in v.items()} for t, v in d.items()})
