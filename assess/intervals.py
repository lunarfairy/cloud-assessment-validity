"""Exact (Clopper-Pearson) 95% intervals for small-sample proportions.
Output: results/intervals.json and results/intervals.csv"""
import json, sys
import pandas as pd
from scipy.stats import beta


def cp(k, n, a=0.05):
    lo = 0.0 if k == 0 else beta.ppf(a / 2, k, n - k + 1)
    hi = 1.0 if k == n else beta.ppf(1 - a / 2, k + 1, n - k)
    return float(lo), float(hi)


def main():
    S = json.load(open("results/summary.json")); rows = []
    for r in S["llm_table"]:
        for m in ("deployable", "live_full", "prov"):
            k = int(r[m]); rows.append({"quantity": f"{r['model']} round {r['round']} {m}", "k": k, "n": 10, **dict(zip(("lo", "hi"), cp(k, 10)))})
    for tag, k, n in (("final worse than initial (all models)", 10, 30), ("final better than initial", 3, 30),
                      ("emulator false accepts", len(S["extra"]["emulator_false_accepts"]), S["extra"]["llm_templates_evaluated"]),
                      ("pack v1 verdict errors, round 0", S["extra"]["pack_v1_disagreements_r0"], S["extra"]["criteria_r0_deployable"]),
                      ("pack v2 verdict errors, round 0", S["extra"]["pack_v2_disagreements_r0"], S["extra"]["criteria_r0_deployable"]),
                      ("R0 deployable passing binding", S["provenance"]["llm_r0_deployable"]["all"], S["provenance"]["llm_r0_deployable"]["n"]),
                      ("naive copies flagged by binding", S["provenance"]["copy_naive"]["n"] - S["provenance"]["copy_naive"]["all"], S["provenance"]["copy_naive"]["n"]),
                      ("disguised copies flagged (normalised similarity)", round(S["similarity"]["calibration"]["disguised_flag"] * 100), 100),
                      ("honest false flag (normalised similarity, half B)", round(S["similarity"]["calibration"]["honest_false_flag_halfB"] * 150), 150)):
        rows.append({"quantity": tag, "k": k, "n": n, **dict(zip(("lo", "hi"), cp(k, n)))})
    vis = S["scoring_bound"]["visibility"]
    for v, d in vis.items():
        for L in ("CK", "PACK_T", "PACK_P", "L2_E2E"):
            k = round(d[L] * d["n"]); rows.append({"quantity": f"detection {v} {L} (bound corpus)", "k": k, "n": d["n"], **dict(zip(("lo", "hi"), cp(k, d["n"])))})
    df = pd.DataFrame(rows); df["p"] = df.k / df.n
    df.to_csv("results/intervals.csv", index=False); json.dump(rows, open("results/intervals.json", "w"), indent=1)
    return df


if __name__ == "__main__":
    print(main().round(3).to_string())
