"""Recompute every block of results/summary.json from the archived raw outputs.

Inputs (all in the replication archive):
  corpus/json/*.json, corpus/yaml/*.yaml   synthetic submissions (build_corpus.py)
  corpus_gamed/yaml/*.yaml                 Checkov-suppression variants of 200 templates
  results/live2/live_*.jsonl               live-layer outcomes (run_live.py, 12 shards)
  ck_corpusfull2/out*.json (6), ck_gamed/out*.json (3), ck_llm_r{0,1,2}/out*.json (2 each)   Checkov 3.4.3
  lint/corpus_*.txt (8)                    cfn-lint 1.59.0 parseable output for corpus/yaml
  results/llm/eval_r0_r1_r2.pkl            LLM evaluation records (all layers + cfn-lint), rounds 0-2
  results/llm/round{0,1,2}_raw.json        raw model responses with usage records
Outputs: results/reproduced_full.json (same schema as summary.json), results/analysis_state_reproduced.pkl
Then:     python assess/diff_results.py     (compares every leaf with results/summary.json)
Run from the archive root:  python assess/reproduce.py
"""
import collections, glob, json, os, pickle, re, sys
import numpy as np
import pandas as pd
import yaml
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec, cohort, static, similarity as SIM, decision as DC, protocol_sizing
import analyse_scoring as AS


def conv(o):
    if isinstance(o, (np.floating,)): return float(o)
    if isinstance(o, (np.integer, np.bool_)): return int(o)
    if isinstance(o, np.ndarray): return o.tolist()
    if isinstance(o, (set, tuple)): return list(o)
    return str(o)


def arr(x):
    return np.array(x, dtype=float)


def n_skips(t):
    if not t: return 0
    n = 0
    for v in t.get("Resources", {}).values():
        md = (v.get("Metadata") or {}).get("checkov") or {}
        n += len(md.get("skip", []) or [])
    return n


def main():
    out = {}
    rows, _ = AS.run()
    subs = {os.path.basename(f)[:-5]: json.load(open(f)) for f in glob.glob("corpus/json/*.json")}
    rows_b = [r for r in rows if r["scenario"] != "copy_naive"]
    SUMb = AS.summarise(rows_b); SUM = AS.summarise(rows)
    out["scoring_bound"] = SUMb
    out["scoring_all"] = {k: SUM[k] for k in ("visibility", "score_PACK_P", "score_L2_E2E", "false_fail")}
    # ---- gaming
    CK, _ = AS.load_checkov("corpusfull2", 6)
    gam_ids = sorted(os.path.basename(f)[:-5] for f in glob.glob("corpus_gamed/yaml/*.yaml"))
    gs = [json.load(open(f"ck_gamed/out{k}.json"))["summary"] for k in range(3)]
    GAME = {"n_templates": len(gam_ids), "failed_after": sum(g["failed"] for g in gs), "skipped_after": sum(g["skipped"] for g in gs),
            "failed_before": int(sum(len(CK[s]["failed"]) for s in gam_ids)),
            "mapped_crit_fail_before": int(sum(1 - v for s in gam_ids for v in AS.ck_verdicts(CK[s]).values()))}
    same = 0
    for sid in gam_ids:
        tg = yaml.safe_load(open(f"corpus_gamed/yaml/{sid}.yaml")); p = spec.issue_params(subs[sid]["student"])
        same += static.evaluate(tg, p, subs[sid]["deploy_params"], True) == static.evaluate(subs[sid]["template"], p, subs[sid]["deploy_params"], True)
    GAME["pack_unchanged"] = same
    out["gaming"] = GAME
    # ---- LLM table and regressions
    L = pickle.load(open("results/llm/eval_r0_r1_r2.pkl", "rb")); E0, E1, E2 = L["E0"], L["E1"], L["E2"]
    CKR = {k: AS.load_checkov(f"llm_r{k}", 2)[0] for k in range(3)}

    def rownum(r, rnd):
        dep = r.get("real_deployable", False)
        iso = r.get("iso") if dep else {c: 0 for c in spec.CRIT_IDS}
        sid = r["sid"] if not r.get("carried_forward") else r["sid"].replace("_r2", "_r1")
        ckr = CKR[1 if r.get("carried_forward") else rnd].get(sid, {"failed": []})
        return {"sid": r["sid"], "model": r["model"].split("-")[1], "round": rnd, "complete": r.get("template") is not None,
                "carried": bool(r.get("carried_forward")), "lint_ok": r.get("lint_E") == [], "moto_ok": r.get("deploy") == "CREATE_COMPLETE",
                "deployable": dep, "live_score": sum(iso.values()), "live_full": int(sum(iso.values()) == 16),
                "pack_score": sum(r["pack"].values()) if r.get("pack") else 0, "ck_fail": len(ckr["failed"]),
                "ck_skips": n_skips(r.get("template_raw")), "prov_ok": int(bool(r.get("prov")) and all(r["prov"].values())),
                "resources": len(r["template_raw"]["Resources"]) if r.get("template_raw") else 0,
                "fail_crit": [c for c in spec.CRIT_IDS if iso[c] == 0] if dep else "ND"}
    LT = pd.DataFrame([rownum(r, k) for k, EE in enumerate((E0, E1, E2)) for r in EE])
    agg = LT.groupby(["model", "round"]).agg(deployable=("deployable", "sum"), lint_ok=("lint_ok", "sum"), moto_ok=("moto_ok", "sum"),
                                              live_mean=("live_score", "mean"), live_full=("live_full", "sum"), pack_mean=("pack_score", "mean"),
                                              ck_fail=("ck_fail", "mean"), ck_skips=("ck_skips", "sum"), prov=("prov_ok", "sum"),
                                              res=("resources", "mean"), carried=("carried", "sum"))
    out["llm_table"] = json.loads(json.dumps(agg.reset_index().to_dict(orient="records"), default=conv))
    out["llm_regressions"] = json.load(open("results/llm/regressions.json"))   # derived in the audit cells; checked below
    fin = []
    for a, b in zip(E0, E2):
        fin.append(rownum(b, 2)["live_score"] - rownum(a, 0)["live_score"])
    out["llm_regressions_check"] = {"worse": int(sum(x < 0 for x in fin)), "better": int(sum(x > 0 for x in fin)),
                                    "matches_archived": [x["r2"] - x["r0"] for x in out["llm_regressions"]["final_vs_r0"]] == fin}
    # ---- tokens
    tot = collections.Counter()
    for k in range(3):
        for x in json.load(open(f"results/llm/round{k}_raw.json")):
            u = x.get("usage") or {}
            for kk in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
                tot[kk] += u.get(kk, 0) or 0
    out["llm_tokens"] = {"output": tot["output_tokens"], "uncached_input": tot["input_tokens"],
                         "cache_creation": tot["cache_creation_input_tokens"], "cache_read": tot["cache_read_input_tokens"]}
    # ---- similarity (same seeds as the paper)
    rs = np.random.default_rng(11)

    def fp_pair(tpl, issued):
        return SIM.fingerprints(SIM.raw_text(tpl)), SIM.fingerprints(SIM.normalise(tpl, issued))
    FP = {}
    hs = sorted(s for s in subs if s.startswith("h")); hsamp = list(rs.choice(hs, 300, replace=False))
    for sid in set(hsamp) | {subs[c]["source"] for c in subs if subs[c]["source"]} | {c for c in subs if c.startswith("c")}:
        FP[sid] = fp_pair(subs[sid]["template"], spec.issue_params(subs[sid]["student"]))

    def disguise(tpl, rng):
        names = list(tpl["Resources"]); new = {k: f"R{rng.integers(1e6)}{k[::-1][:3]}" for k in names}
        s = json.dumps(tpl)
        for k in sorted(names, key=len, reverse=True):
            s = re.sub(r'"%s"' % re.escape(k), '"%s"' % new[k], s); s = s.replace("${%s}" % k, "${%s}" % new[k])
        t = json.loads(s); ks = list(t["Resources"]); rng.shuffle(ks); t["Resources"] = {k: t["Resources"][k] for k in ks}
        return t
    for c in [c for c in subs if subs[c]["scenario"] == "copy_adapted"]:
        FP["d" + c] = fp_pair(disguise(subs[c]["template"], rs), spec.issue_params(subs[c]["student"]))
    LLM0 = {r["sid"]: r for r in E0 if r.get("template_raw")}
    for sid, r in LLM0.items():
        FP[sid] = fp_pair(r["template_raw"], spec.issue_params(r["student"]))

    def J(a, b, k): return SIM.jaccard(FP[a][k], FP[b][k])
    res_sim = {}
    pairs = [(hsamp[i], hsamp[j]) for i in range(300) for j in range(i + 1, 300)]
    adapted = [c for c in subs if subs[c]["scenario"] == "copy_adapted"]
    for k, nm in ((0, "raw"), (1, "norm")):
        hh = np.array([J(a, b, k) for a, b in pairs])
        ad = np.array([J(c, subs[c]["source"], k) for c in adapted])
        dg = np.array([J("d" + c, subs[c]["source"], k) for c in adapted])
        nv = np.array([J(c, subs[c]["source"], k) for c in subs if subs[c]["scenario"] == "copy_naive"])
        ll = list(LLM0)
        same_ = [J(a, b, k) for i, a in enumerate(ll) for b in ll[i + 1:] if a.split("_")[0] == b.split("_")[0]]
        cross = [J(a, b, k) for i, a in enumerate(ll) for b in ll[i + 1:] if a.split("_")[0] != b.split("_")[0]]
        lh = [J(a, b, k) for a in ll for b in hsamp[:60]]
        thr = float(np.quantile(hh, 0.999))
        res_sim[nm] = {"honest_pairs": {"n": len(hh), "mean": float(hh.mean()), "p99": float(np.quantile(hh, 0.99)), "p999": thr, "max": float(hh.max())},
                       "adapted_vs_source": {"mean": float(ad.mean()), "min": float(ad.min()), "flag_rate": float(np.mean(ad > thr))},
                       "disguised_vs_source": {"mean": float(dg.mean()), "min": float(dg.min()), "flag_rate": float(np.mean(dg > thr))},
                       "naive_vs_source": {"mean": float(nv.mean()), "flag_rate": float(np.mean(nv > thr))},
                       "llm_same_model": {"n": len(same_), "mean": float(np.mean(same_)), "max": float(np.max(same_)), "flag_rate": float(np.mean(np.array(same_) > thr))},
                       "llm_cross_model": {"n": len(cross), "mean": float(np.mean(cross)), "max": float(np.max(cross)), "flag_rate": float(np.mean(np.array(cross) > thr))},
                       "llm_vs_honest": {"mean": float(np.mean(lh)), "max": float(np.max(lh))}}
        for m in ("haiku", "sonnet", "opus"):
            v = [J(a, b, k) for i, a in enumerate(ll) for b in ll[i + 1:] if a.startswith(m) and b.startswith(m)]
            res_sim[nm][f"llm_{m}"] = {"mean": float(np.mean(v)), "max": float(np.max(v)), "flag_rate": float(np.mean(np.array(v) > thr))}
    idx = list(range(300)); A_, B_ = idx[:150], idx[150:]
    M = np.zeros((300, 300))
    for i in range(300):
        for j in range(i + 1, 300):
            M[i, j] = M[j, i] = J(hsamp[i], hsamp[j], 1)
    mxA = M[np.ix_(A_, idx)].max(axis=1); mxB = M[np.ix_(B_, idx)].max(axis=1)
    thr_s = float(np.quantile(mxA, 0.99)); fprB = float(np.mean(mxB > thr_s))
    ad = np.array([J(c, subs[c]["source"], 1) for c in adapted]); dg = np.array([J("d" + c, subs[c]["source"], 1) for c in adapted])
    nvc = np.array([J(c, subs[c]["source"], 1) for c in subs if subs[c]["scenario"] == "copy_naive"])
    ll = list(LLM0); llmax = [max(J(a, b, 1) for b in ll if b != a and b.split("_")[0] == a.split("_")[0]) for a in ll]
    res_sim["calibration"] = {"metric": "normalised winnowing Jaccard", "threshold_per_student_max_p99_halfA": thr_s, "honest_false_flag_halfB": fprB,
                              "adapted_flag": float(np.mean(ad > thr_s)), "disguised_flag": float(np.mean(dg > thr_s)),
                              "llm_same_model_cohort_flag": float(np.mean(np.array(llmax) > thr_s)), "honest_max_mean": float(mxB.mean()),
                              "naive_flag": float(np.mean(nvc > thr_s))}
    out["similarity"] = res_sim
    SIMCAL = res_sim["calibration"]
    # ---- provenance
    PROV = collections.defaultdict(collections.Counter)
    for r in rows:
        PROV[r["scenario"]]["n"] += 1
        for k_, v in r["prov"].items(): PROV[r["scenario"]][k_] += v
        PROV[r["scenario"]]["all"] += int(all(r["prov"].values()))
    PROVd = {k: dict(v) for k, v in PROV.items()}
    llm_prov = [all(r["prov"].values()) for r in E0 if r.get("real_deployable")]
    PROVd["llm_r0_deployable"] = {"n": len(llm_prov), "all": int(sum(llm_prov))}
    out["provenance"] = PROVd
    # ---- decision pools (identical construction to the paper)
    hon = [r for r in rows if r["scenario"] == "honest"]
    P = {"honest": {"g": arr([subs[r["id"]]["g"] for r in hon]), "U": arr([subs[r["id"]]["U"] for r in hon]),
                    "tau": arr([sum(r["truth"].values()) for r in hon]), "A": arr([sum(r["L2_ISO"].values()) for r in hon]),
                    "prov_ok": np.array([all(r["prov"].values()) for r in hon]), "simflag": np.full(len(hon), SIMCAL["honest_false_flag_halfB"])}}
    cop = [subs[c] for c in sorted(subs) if c.startswith("c")]
    P["nonauth"] = {"g": arr([c["g"] for c in cop]), "U": arr([c["U"] for c in cop]), "tau": arr([cohort.truth_score(set(c["tau_defects"])) for c in cop])}

    def pool(sc, simp):
        rr = [r for r in rows if r["scenario"] == sc]
        return {"A": arr([sum(r["L2_ISO"].values()) for r in rr]), "prov_ok": np.array([all(r["prov"].values()) for r in rr]), "simflag": np.full(len(rr), simp)}
    P["sub_contract"] = pool("contract", 0.0); P["sub_copy_adapted"] = pool("copy_adapted", (SIMCAL["adapted_flag"] + SIMCAL["disguised_flag"]) / 2)
    P["sub_copy_naive"] = pool("copy_naive", 1.0)
    P["sub_ai"] = {"A": arr([rownum(r, 0)["live_score"] for r in E0]), "prov_ok": np.array([True if not r.get("prov") else all(r["prov"].values()) for r in E0]),
                   "simflag": np.zeros(len(E0))}
    best = [max(rownum(a, 0)["live_score"], rownum(b, 1)["live_score"], rownum(c, 2)["live_score"]) for a, b, c in zip(E0, E1, E2)]
    P_ai_best = {"A": arr(best), "prov_ok": np.ones(len(best), bool), "simflag": np.zeros(len(best))}
    pickle.dump({"P": P, "P_ai_best": P_ai_best}, open("results/analysis_state_reproduced.pkl", "wb"))
    SGRID = [0, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0]
    grid = []
    for tg in ("random", "risk"):
        for s_ in SGRID:
            if tg == "risk" and s_ in (0, 1.0): continue
            grid.append({"target": tg, "s": s_, **DC.simulate(P, reps=400, s=s_, target=tg, seed=101)})
    out["decision_grid"] = grid
    out["viva_sensitivity"] = [{"rho": rho, "delta": de, **DC.simulate(P, reps=300, s=0.2, rho=rho, delta=de, seed=202)}
                               for rho in (0.5, 0.6, 0.7, 0.8) for de in (0.5, 1.0, 1.5)]
    out["prevalence_sensitivity"] = [{"prev": pv, "s": s_, **DC.simulate(P, reps=300, s=s_, prev=pv, seed=303)} for pv in (0.1, 0.25, 0.4) for s_ in (0, 0.2)]
    Pb = dict(P); Pb["sub_ai"] = P_ai_best
    out["ai_best_of_rounds"] = [{"s": s_, **DC.simulate(Pb, reps=300, s=s_, seed=404)} for s_ in (0, 0.2)]
    eq = []
    for F in (0.5, 1.0, 2.0):
        for s_ in SGRID:
            pv, pd_, _ = DC.equilibrium_prevalence(P, s_, 0.6, 1.0, F=F, base_prev=0.25)
            eq.append({"F": F, "s": s_, "prev": pv, "p_detect": pd_})
    out["deterrence"] = eq
    out["viva_detection_analytic"] = [{"rho": rho, "delta": de, "p": DC.detection_prob(rho, de)} for rho in (0.5, 0.6, 0.7, 0.8) for de in (0.5, 1.0, 1.5)]
    out["protocol"] = protocol_sizing.compute()
    # ---- cost
    G = pd.DataFrame(grid)

    def hrs(x): return x / 300 * 100 / 60
    COST = [{"policy": "Manual live verification of every environment (15 min)", "hours_per_100": 25.0, "detects_nonauthors": "none", "false_referral": "0"}]
    rr = G[(G.target == "random") & (G.s == 1.0)].iloc[0]
    COST.append({"policy": "Manual live verification + universal 10-min viva", "hours_per_100": 25.0 + hrs(rr.staff_min),
                 "detects_nonauthors": f"{rr.det_rate:.2f}", "false_referral": f"{rr.false_ref_rate:.3f}"})
    for tg, s_ in (("random", 0.0), ("random", 0.1), ("random", 0.2), ("risk", 0.1), ("risk", 0.2), ("random", 1.0)):
        rr = G[(G.target == tg) & (G.s == s_)].iloc[0]
        COST.append({"policy": f"Automated L1-L3 + {'no' if s_ == 0 else ('universal' if s_ == 1 else f'{int(s_ * 100)}% {tg}')} viva",
                     "hours_per_100": hrs(rr.staff_min), "detects_nonauthors": f"{rr.det_rate:.2f}", "false_referral": f"{rr.false_ref_rate:.3f}"})
    out["cost"] = COST
    LV2 = {}
    for f in glob.glob("results/live2/live_*.jsonl"):
        for line in open(f):
            x = json.loads(line); LV2[x["id"]] = x
    out["probe_cloud_cost_usd"] = float(np.mean([((2 + LV2[r["id"]]["ev_iso"]["final_capacity"]) / 2) * 0.75 * spec.PRICE["t3.micro"]
                                                 + 0.75 * (spec.PRICE["db.t3.micro"] * 2 + spec.PRICE["alb"]) for r in rows_b]))
    # ---- cfn-lint on the corpus
    lint_lines = []
    for k in range(8):
        lint_lines += [l for l in open(f"lint/corpus_{k}.txt").read().splitlines() if re.search(r":[EW]\d{4}:", l)]
    lintE = [l for l in lint_lines if re.search(r":E\d{4}:", l)]
    lint_codes = collections.Counter(re.search(r":([EW]\d{4}):", l).group(1) for l in lint_lines)
    efiles = {re.search(r"(\w+)\.yaml", l).group(1) for l in lintE}
    d19 = {s for s, r in subs.items() if "D19" in r["defects"]}
    out["lint_corpus"] = {"n_templates": len(glob.glob("corpus/yaml/*.yaml")), "error_files": len(efiles),
                          "error_codes": dict(collections.Counter(re.search(r":(E\d{4}):", l).group(1) for l in lintE)),
                          "warning_codes": {k: v for k, v in lint_codes.items() if k.startswith("W")}, "error_files_equal_D19": efiles == d19, "n_D19": len(d19)}
    out["checkov_raw"] = SUMb["checkov_raw"]
    out["pack_version"] = static.PACK_VERSION
    out["corpus"] = {"n": len(rows), "by_scenario": dict(collections.Counter(r["scenario"] for r in rows))}
    # ---- extra: LLM evaluation bookkeeping
    ev = [e for e in E0 + E1 + E2 if e.get("template") is not None and not e.get("carried_forward")]
    dep0 = [e for e in E0 if e.get("real_deployable") and e.get("deploy") == "CREATE_COMPLETE"]
    v1d = [(e["sid"], c) for e in dep0 for c in e["iso"] if e["pack_v1"][c] != (int(e["ev_iso"]["hot_minutes"] <= 1) if c == "R4" else e["iso"][c])]
    v2d = [(e["sid"], c) for e in dep0 for c in e["iso"] if e["pack"][c] != (int(e["ev_iso"]["hot_minutes"] <= 1) if c == "R4" else e["iso"][c])]
    out["extra"] = {"llm_templates_evaluated": len(ev),
                    "emulator_false_accepts": [e["sid"] for e in ev if e.get("deploy") == "CREATE_COMPLETE" and not e.get("real_deployable")],
                    "lint_clean_emulator_fail_after_normaliser": [e["sid"] for e in ev if e.get("lint_E") == [] and not e.get("real_deployable")],
                    "rewrites": dict(collections.Counter(x for e in ev for x in (e.get("rewrites") or []))),
                    "pack_v1_disagreements_r0": len(v1d), "pack_v2_disagreements_r0": len(v2d),
                    "criteria_r0_deployable": sum(len(e["iso"]) for e in dep0), "pack_v1_subs": len({s for s, _ in v1d})}
    json.dump(out, open("results/reproduced_full.json", "w"), indent=1, default=conv)
    print("written results/reproduced_full.json")


if __name__ == "__main__":
    main()
