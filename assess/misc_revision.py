"""Supplementary summary quantities (results/misc_revision.json): honest-only corpus statistics, hardened Checkov
rule on the gamed corpus, mapped-only Checkov score, submission-clustered bootstrap intervals, extra decision outputs
(examined-honest failure by quintile, PPV, false pass/fail) and staff-time break-even."""
import collections, glob, json, os, pickle, sys
import numpy as np, yaml
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec, decision as DC
import analyse_scoring as AS


def main():
    out = {}
    subs = {os.path.basename(f)[:-5]: json.load(open(f)) for f in glob.glob("corpus/json/*.json")}
    T = {sc: np.array([sum(spec.truth_from_defects(set(r["defects"])).values()) for r in subs.values() if r["scenario"] == sc])
         for sc in ("honest", "copy_adapted", "contract")}
    hon = T["honest"]; bound = np.concatenate(list(T.values()))
    out["truth_stats"] = {k: {"mean": float(v.mean()), "sd": float(v.std()), "full": float(np.mean(v == 16)), "n": len(v)} for k, v in (("honest", hon), ("bound", bound))}
    CK, _ = AS.load_checkov("corpusfull2", 6)
    gam = sorted(os.path.basename(f)[:-5] for f in glob.glob("corpus_gamed/yaml/*.yaml")); match = 0; ns = 0
    for sid in gam:
        tg = yaml.safe_load(open(f"corpus_gamed/yaml/{sid}.yaml"))
        sk = {(x["id"], rn) for rn, r in tg["Resources"].items() for x in (((r.get("Metadata") or {}).get("checkov") or {}).get("skip", []) or [])}
        fl = {(c, res.split(".")[-1]) for c, res in CK[sid]["failed"]}; ns += len(sk); match += sk == fl
    out["checkov_hardened"] = {"n_templates": len(gam), "suppression_sets_equal_failure_sets": match, "suppressions": ns,
                               "mapped_criterion_failures_hardened": int(sum(1 - v for s in gam for v in AS.ck_verdicts(CK[s]).values()))}
    rows, _ = AS.run(); rb = [r for r in rows if r["scenario"] != "copy_naive"]
    Tt = np.array([sum(r["truth"].values()) for r in rb]); Sck = np.array([16 - sum(1 - v for v in r["CK"].values()) for r in rb])
    six = list(AS.CK_MAP)
    T6 = np.array([sum(r["truth"][c] for c in six) for r in rb]); C6 = np.array([sum(r["CK"][c] for c in six) for r in rb]); P6 = np.array([sum(r["PACK_P"][c] for c in six) for r in rb])
    out["checkov_mapped_only"] = {"r_score_all16": float(np.corrcoef(Sck, Tt)[0, 1]), "r_six": float(np.corrcoef(C6, T6)[0, 1]), "pack_r_six": float(np.corrcoef(P6, T6)[0, 1])}
    rng = np.random.default_rng(5); n = len(rb)
    a = np.array([sum(1 for c, v in r["L2_E2E"].items() if r["truth"][c] == 1 and v == 0) for r in rb]); d = np.array([sum(r["truth"].values()) for r in rb])
    bs = [a[i].sum() / d[i].sum() for i in (rng.integers(n, size=n) for _ in range(2000))]
    out["cluster_bootstrap_e2e_false_fail"] = [float(a.sum() / d.sum())] + [float(x) for x in np.quantile(bs, [0.025, 0.975])]
    S = pickle.load(open("results/analysis_state.pkl", "rb")); P = S["P"]; EX = {}
    for nm, kw in {"none": dict(s=0.0), "random20": dict(s=0.2, target="random"), "risk20": dict(s=0.2, target="risk"), "universal": dict(s=1.0, target="random")}.items():
        r = DC.simulate(P, reps=400, seed=101, extra_outputs=True, **kw)
        EX[nm] = {k: (r[k] if not isinstance(r[k], list) else r[k]) for k in ("r_policy", "det_rate", "false_ref_rate", "honest_examined_fail", "false_pass", "false_fail",
                                                                            "ppv_referral", "r_policy_g", "r_quiz_tau", "staff_min", "honest_examined_fail_by_quintile")}
    out["decision_extra_outputs"] = EX; out["always_pass_share"] = float(np.mean(P["honest"]["tau"] >= 8))
    hrs = lambda m: m / 300 * 100 / 60
    C = {"manual_live_per100": 25.0, "manual_plus_L3_per100": 25.0 + hrs(EX["none"]["staff_min"]), "auto_risk20": hrs(EX["risk20"]["staff_min"])}
    for q in (0, 2, 5):
        s_ = (C["manual_live_per100"] - C["auto_risk20"] - q * 100 / 60) / 100
        C[f"breakeven_students_quiz{q}"] = {F: F / s_ for F in (40, 80, 120)}
    out["cost"] = C
    json.dump(out, open("results/misc_revision.json", "w"), indent=1)


if __name__ == "__main__":
    main(); print("written results/misc_revision.json")
