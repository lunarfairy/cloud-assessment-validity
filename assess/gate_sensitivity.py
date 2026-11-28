"""Deployability-gate sensitivity for the synthetic corpus.
Primary analysis: every corpus template is treated as deployed (all 1,100 reached CREATE_COMPLETE in the emulator),
and D19 (MaxSize = MinSize under a target-tracking policy) is the R4 defect it was designed to be. cfn-lint 1.59 flags
D19 under the semantic rule E3712 (added in cfn-lint 1.49); whether CloudFormation itself rejects it is unverified.
The LLM harness gated on cfn-lint errors; none of the LLM lint failures was E3712.
This script applies the LLM gate uniformly to the corpus (lint error -> non-deployable -> 0 on every live criterion)
and reports two variants: GATE_A (operational marks zeroed, criterion-local label truth kept) and GATE_AT (marks
and truth both zeroed: the system does not exist). Static layers are reported ungated and gated.
Outputs results/gate_sensitivity.json"""
import json, os, pickle, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec, decision as DC
import analyse_scoring as AS


def score_stats(rows, L, truth_key="truth"):
    T = np.array([sum(r[truth_key].values()) for r in rows]); S = np.array([sum(r[L].values()) for r in rows])
    num = den = 0
    for r in rows:
        for c, v in r[L].items():
            if r[truth_key][c] == 1: den += 1; num += int(v == 0)
    agree = np.mean([r[L][c] == r[truth_key][c] for r in rows for c in r[L]])
    return {"r": float(np.corrcoef(S, T)[0, 1]), "mae": float(np.mean(np.abs(S - T))), "bias": float(np.mean(S - T)),
            "exact": float(np.mean(S == T)), "false_fail_rate": num / den, "criterion_agreement": float(agree)}


def main():
    rows, _ = AS.run()
    rows = [r for r in rows if r["scenario"] != "copy_naive"]
    gate = {r["id"]: ("D19" in r["defects"]) for r in rows}
    zero = {c: 0 for c in spec.CRIT_IDS}
    for r in rows:
        g = gate[r["id"]]
        r["truth_gated"] = zero if g else r["truth"]
        for L in ("L2_E2E", "L2_ISO", "PACK_P", "PACK_T"):
            r[L + "_g"] = zero if g else r[L]
    out = {"n_bound": len(rows), "n_gated": int(sum(gate.values())),
           "n_gated_by_scenario": {s: int(sum(gate[r["id"]] for r in rows if r["scenario"] == s)) for s in ("honest", "copy_adapted", "contract")},
           "ungated_label": {L: score_stats(rows, L) for L in ("PACK_P", "L2_E2E", "L2_ISO")},
           "gateA_label": {L: score_stats(rows, L + "_g") for L in ("PACK_P", "L2_E2E", "L2_ISO")},
           "gateAT_gatedtruth": {L: score_stats(rows, L + "_g", "truth_gated") for L in ("PACK_P", "L2_E2E", "L2_ISO")},
           "gateAT_static_ungated": {L: score_stats(rows, L, "truth_gated") for L in ("PACK_P",)}}
    # decision model with gated pools
    S = pickle.load(open("results/analysis_state.pkl", "rb")); P = S["P"]
    hon = sorted([r for r in rows if r["scenario"] == "honest"], key=lambda r: r["id"])
    ada = sorted([r for r in rows if r["scenario"] == "copy_adapted"], key=lambda r: r["id"])
    gh = np.array([gate[r["id"]] for r in hon]); ga = np.array([gate[r["id"]] for r in ada])
    assert np.allclose(P["honest"]["A"], [sum(r["L2_ISO"].values()) for r in hon])
    assert np.allclose(P["sub_copy_adapted"]["A"], [sum(r["L2_ISO"].values()) for r in ada])
    variants = {}
    for nm, zero_tau in (("gateA", False), ("gateAT", True)):
        Q = {k: {kk: np.array(vv, copy=True) for kk, vv in v.items()} for k, v in P.items()}
        Q["honest"]["A"][gh] = 0; Q["sub_copy_adapted"]["A"][ga] = 0
        if zero_tau:
            Q["honest"]["tau"][gh] = 0
        res = {}
        for pol, kw in {"no_defence": dict(s=0.0), "random_20": dict(s=0.2, target="random"), "risk_20": dict(s=0.2, target="risk"),
                        "universal": dict(s=1.0, target="random")}.items():
            r = DC.simulate(Q, reps=400, seed=101, **kw)
            res[pol] = {m: r[m] for m in ("r_auto", "r_policy", "det_rate", "false_ref_rate", "acc_auto", "acc_policy", "staff_min")}
        res["deterrence_F1"] = {s_: DC.equilibrium_prevalence(Q, s_, 0.6, 1.0, F=1.0, base_prev=0.25)[0] for s_ in (0.2, 0.5, 1.0)}
        res["honest_tau_mean"] = float(Q["honest"]["tau"].mean()); res["honest_tau_sd"] = float(Q["honest"]["tau"].std())
        variants[nm] = res
    out["decision"] = variants
    json.dump(out, open("results/gate_sensitivity.json", "w"), indent=1)
    return out


if __name__ == "__main__":
    o = main()
    print(json.dumps({k: o[k] for k in ("n_gated", "n_gated_by_scenario")}))
    for k in ("ungated_label", "gateA_label", "gateAT_gatedtruth"):
        print(k, {L: {m: round(v, 3) for m, v in d.items()} for L, d in o[k].items()})
    for nm, d in o["decision"].items():
        print(nm, {p: (round(v["r_policy"], 3), round(v["det_rate"], 3)) for p, v in d.items() if isinstance(v, dict) and "r_policy" in v}, d["deterrence_F1"])
