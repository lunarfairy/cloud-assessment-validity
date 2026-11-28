"""Scoring inference on the synthetic corpus: agreement of each layer with ground truth.

Layers
  CK      Checkov 3.4.3 built-in policies mapped a priori to 6 rubric criteria (others: no evidence)
  PACK_T  course policy pack (v2) on the submitted template only
  PACK_P  course policy pack (v2) on the template merged with the declared parameter file
  L2_E2E  live inspection + end-to-end probes
  L2_ISO  live inspection + isolating probes
Ground truth: criterion status of the deployed system implied by the realised defect set.
"""
import collections, glob, json, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec, static

CK_MAP = {"S2": ["CKV_AWS_24", "CKV_AWS_25"], "S3": ["CKV_AWS_17"],
          "S4": ["CKV_AWS_53", "CKV_AWS_54", "CKV_AWS_55", "CKV_AWS_56", "CKV_AWS_70"], "S5": ["CKV_AWS_16"],
          "S6": ["CKV_AWS_62", "CKV_AWS_63", "CKV_AWS_107", "CKV_AWS_108", "CKV_AWS_109", "CKV_AWS_110", "CKV_AWS_111"],
          "R2": ["CKV_AWS_157"]}


def load_checkov(tag, n):
    res, names = {}, {}
    for k in range(n):
        J = json.loads(open(f"ck_{tag}/out{k}.json").read()); J = J if isinstance(J, list) else [J]
        for blk in J:
            if blk.get("check_type") != "cloudformation":
                continue
            for kind in ("passed_checks", "failed_checks", "skipped_checks"):
                for c in blk["results"].get(kind, []):
                    sid = os.path.basename(c["file_path"]).replace(".yaml", "")
                    d = res.setdefault(sid, {"passed": [], "failed": [], "skipped": []})
                    d[kind.split("_")[0]].append((c["check_id"], c["resource"]))
                    names[c["check_id"]] = c["check_name"]
    return res, names


def ck_verdicts(entry):
    failed = {c for c, _ in entry["failed"]}
    return {c: int(not (failed & set(ids))) for c, ids in CK_MAP.items()}


def kappa(a, b):
    a, b = np.asarray(a), np.asarray(b)
    po = np.mean(a == b); pa = a.mean(); pb = b.mean()
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def run(corpus="corpus/json", livedir="results/live2", ck_tag="corpusfull2", ck_n=6):
    subs = {os.path.basename(f)[:-5]: json.load(open(f)) for f in glob.glob(f"{corpus}/*.json")}
    LV = {}
    for f in glob.glob(f"{livedir}/live_*.jsonl"):
        for line in open(f):
            r = json.loads(line); LV[r["id"]] = r
    CK, CKN = load_checkov(ck_tag, ck_n)
    rows = []
    for sid, rec in sorted(subs.items()):
        p = spec.issue_params(rec["student"])
        lv = LV[sid]
        row = {"id": sid, "scenario": rec["scenario"], "defects": rec["defects"],
               "truth": spec.truth_from_defects(set(rec["defects"])),
               "PACK_T": static.evaluate(rec["template"], p, rec["deploy_params"], use_params=False),
               "PACK_P": static.evaluate(rec["template"], p, rec["deploy_params"], use_params=True),
               "L2_E2E": lv["e2e"], "L2_ISO": lv["iso"], "prov": lv["prov"], "ev": lv["ev"],
               "CK": ck_verdicts(CK[sid]), "ck_failed": sorted({c for c, _ in CK[sid]["failed"]}),
               "ck_npass": len(CK[sid]["passed"]), "ck_nfail": len(CK[sid]["failed"])}
        rows.append(row)
    return rows, CKN


def summarise(rows):
    layers = ["CK", "PACK_T", "PACK_P", "L2_E2E", "L2_ISO"]
    out = {"n": len(rows)}
    # per-criterion agreement
    crit = {}
    for c in spec.CRIT_IDS:
        t = [r["truth"][c] for r in rows]
        crit[c] = {"base_violation_rate": float(1 - np.mean(t))}
        for L in layers:
            if c not in rows[0][L]:
                crit[c][L] = None; continue
            v = [r[L][c] for r in rows]
            tt, vv = np.array(t), np.array(v)
            sens = float(np.mean(vv[tt == 0] == 0)) if (tt == 0).any() else None      # violation detected
            spec_ = float(np.mean(vv[tt == 1] == 1)) if (tt == 1).any() else None     # met criterion credited
            crit[c][L] = {"acc": float(np.mean(tt == vv)), "sens": sens, "spec": spec_, "kappa": float(kappa(tt, vv))}
    out["criteria"] = crit
    # detection of each defect instance by visibility class
    vis = collections.defaultdict(lambda: collections.Counter())
    for r in rows:
        for d in r["defects"]:
            v = spec.VIS_OF[d]; c = spec.CRIT_OF[d]
            vis[v]["n"] += 1
            for L in layers:
                if c in r[L]:
                    vis[v][L] += int(r[L][c] == 0)
                vis[v][L + "_cov"] += int(c in r[L])
    out["visibility"] = {v: {L: (cnt[L] / cnt["n"]) for L in layers} | {"n": cnt["n"]} for v, cnt in sorted(vis.items())}
    perdef = {}
    for d in spec.DEFECT_IDS:
        rr = [r for r in rows if d in r["defects"]]
        perdef[d] = {"n": len(rr), "criterion": spec.CRIT_OF[d], "visibility": spec.VIS_OF[d]}
        for L in layers:
            c = spec.CRIT_OF[d]
            perdef[d][L] = (float(np.mean([r[L][c] == 0 for r in rr])) if rr and c in rr[0][L] else None)
    out["per_defect"] = perdef
    # false failures on met criteria (specificity) pooled
    spec_pool = {}
    for L in layers:
        num = den = 0
        for r in rows:
            for c, v in r[L].items():
                if r["truth"][c] == 1:
                    den += 1; num += int(v == 0)
        spec_pool[L] = {"false_fail_rate": num / den if den else None}
    out["false_fail"] = spec_pool
    # score level
    T = np.array([sum(r["truth"].values()) for r in rows])
    for L in ["PACK_T", "PACK_P", "L2_E2E", "L2_ISO"]:
        S = np.array([sum(r[L].values()) for r in rows])
        out[f"score_{L}"] = {"r": float(np.corrcoef(S, T)[0, 1]), "mae": float(np.mean(np.abs(S - T))),
                             "mean_bias": float(np.mean(S - T)), "exact": float(np.mean(S == T))}
    raw = np.array([r["ck_npass"] / (r["ck_npass"] + r["ck_nfail"]) for r in rows])
    out["checkov_raw"] = {"r_with_truth": float(np.corrcoef(raw, T)[0, 1]), "mean": float(raw.mean()), "sd": float(raw.std()),
                          "share_failures_mapped": float(np.mean([len(set(r["ck_failed"]) & set(sum(CK_MAP.values(), []))) /
                                                                  max(1, len(r["ck_failed"])) for r in rows])),
                          "universal_failures": None}
    allf = collections.Counter(c for r in rows for c in r["ck_failed"])
    out["checkov_raw"]["universal_failures"] = sorted([c for c, n in allf.items() if n == len(rows)])
    out["checkov_raw"]["n_distinct_failed"] = len(allf)
    out["truth_score"] = {"mean": float(T.mean()), "sd": float(T.std()), "p_full": float(np.mean(T == 16))}
    # combined rule: criterion credited only if static pack (with params) and isolating live both pass
    comb = [{c: int(r["PACK_P"][c] and r["L2_ISO"][c]) for c in spec.CRIT_IDS} for r in rows]
    S = np.array([sum(x.values()) for x in comb])
    out["score_COMBINED"] = {"r": float(np.corrcoef(S, T)[0, 1]), "mae": float(np.mean(np.abs(S - T))), "exact": float(np.mean(S == T))}
    return out
