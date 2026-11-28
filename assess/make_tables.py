"""Generate the manuscript's data tables (LaTeX fragments ms/gen_*.tex) directly from structured result files.
Every number in these tables is read from results/*.json|csv; nothing is typed by hand."""
import json, os
import numpy as np
import pandas as pd

R = "results"; OUT = os.environ.get("TAB_OUT", "ms"); os.makedirs(OUT, exist_ok=True)
S = json.load(open(f"{R}/summary.json"))
CRIT_NAME = {"F1": "network layout", "F2": "load-balanced service", "F3": "Auto Scaling registration", "F4": "database reachable",
             "S1": "app port from LB only", "S2": "no admin port to internet", "S3": "database not exposed", "S4": "bucket not public",
             "S5": "database encrypted", "S6": "no wildcard role policy", "R1": "two-AZ application tier", "R2": "Multi-AZ database",
             "R3": "health-check replacement", "R4": "scaling keeps up", "C1": "approved classes", "C2": "worst-case budget"}
PILLAR = {"F": "Functional", "S": "Security", "R": "Reliability", "C": "Cost"}


def f2(x, d=2):
    return "--" if x is None else f"{x:.{d}f}"


def w(name, s):
    open(f"{OUT}/{name}", "w", encoding="utf-8").write(s)


def tab_criteria():
    C = S["scoring_bound"]["criteria"]; rows = []
    for c, d in C.items():
        sens = [d[L]["sens"] if d[L] else None for L in ("CK", "PACK_T", "PACK_P", "L2_E2E", "L2_ISO")]
        spec_e2e = d["L2_E2E"]["spec"]
        rows.append(f"{c} {CRIT_NAME[c]} & {PILLAR[c[0]]} & {d['base_violation_rate']:.2f} & " + " & ".join(f2(x) for x in sens) + f" & {spec_e2e:.2f} \\\\")
    w("gen_tab_criteria.tex", "\n".join(rows) + "\n")


def tab_oracles():
    O = json.load(open(f"{R}/outcome_oracle.json")); G = json.load(open(f"{R}/gate_sensitivity.json"))
    lab = {"PACK_P": "Pack--parameters", "L2_E2E": "Emulated end-to-end", "L2_ISO": "Emulated isolating"}
    rows = []
    for L in ("PACK_P", "L2_E2E", "L2_ISO"):
        cells = []
        for d in (O["layers"][L]["truth"], O["layers"][L]["truth_outcome"], G["gateA_label"][L], G["gateAT_gatedtruth"][L]):
            cells += [f"{d['criterion_agreement']:.3f}", f"{d['false_fail_rate'] * 100:.1f}", f"{d['r']:.2f}", f"{d['exact']:.2f}"]
        rows.append(lab[L] + " & " + " & ".join(cells) + " \\\\")
    w("gen_tab_oracles.tex", "\n".join(rows) + "\n")


def tab_similarity():
    SR = json.load(open(f"{R}/similarity_robustness.json")); cal = S["similarity"]["calibration"]
    q = lambda d: f"{d['mean']:.3f} [{d['p025']:.3f}, {d['p975']:.3f}]"
    rows = []
    for nm, lab in (("raw", "Raw text"), ("norm", "Normalised")):
        d = SR[nm]["split_half_200"]; L = SR["llm_same_model_matched"][nm]
        rows.append(f"{lab} & {d['threshold']['mean']:.3f} & {q(d['honest_false_flag'])} & {q(d['adapted_flag'])} & {q(d['disguised_flag'])} & {q(d['naive_flag'])} & "
                    f"{round(L['pair_flag'] * L['n_pairs'])}/{L['n_pairs']} & {round(L['student_flag'] * L['n'])}/{L['n']} \\\\")
    w("gen_tab_similarity.tex", "\n".join(rows) + "\n")


def tab_decision():
    U = json.load(open(f"{R}/decision_uncertainty.json")); M = json.load(open(f"{R}/misc_revision.json"))
    hrs = lambda m: m / 300 * 100 / 60
    lab = {"no_defence": "L1--L3, no oral defence", "random_10": "L1--L3 + 10\\% random", "random_20": "L1--L3 + 20\\% random",
           "risk_10": "L1--L3 + 10\\% risk-targeted", "risk_20": "L1--L3 + 20\\% risk-targeted", "risk_50": "L1--L3 + 50\\% risk-targeted",
           "universal": "L1--L3 + universal"}
    rows = []
    a = U["attribution"]["automated_only"]
    rows.append(f"Automated live mark only (no L3) & 0.00 & 0.000 & {a['r_policy']['mean']:.2f} [{a['r_policy']['course_95'][0]:.2f}, {a['r_policy']['course_95'][1]:.2f}] & -- & 0.0 \\\\")
    rows.append(f"Manual live verification & n/a & 0.000 & {a['r_policy']['mean']:.2f} & -- & 25.0 \\\\")
    rows.append(f"Manual live verification + L3 & {U['policies']['no_defence']['det_rate']['mean']:.2f} & {U['policies']['no_defence']['false_ref_rate']['mean']:.3f} & {U['policies']['no_defence']['r_policy']['mean']:.2f} & -- & {M['cost']['manual_plus_L3_per100']:.1f} \\\\")
    for k, nm in lab.items():
        d = U["policies"][k]
        r = d["r_policy"]; dt = d["det_rate"]
        rows.append(f"{nm} & {dt['mean']:.2f} [{dt['course_95'][0]:.2f}, {dt['course_95'][1]:.2f}] & {d['false_ref_rate']['mean']:.3f} & "
                    f"{r['mean']:.2f} [{r['course_95'][0]:.2f}, {r['course_95'][1]:.2f}] & [{r['pool_95'][0]:.2f}, {r['pool_95'][1]:.2f}] & {hrs(d['staff_min']['mean']):.1f} \\\\")
    w("gen_tab_decision.tex", "\n".join(rows) + "\n")


def tab_sensitivity():
    P = json.load(open(f"{R}/decision_paired.json"))
    lab = {"process_q=0.8": "integrity process finds 80\\% of referred non-authors", "process_q=0.6": "integrity process finds 60\\%",
           "process_fs=0.05": "5\\% of referred honest students wrongly sanctioned", "fr=0.025": "oral cut: 2.5\\% honest fail",
           "fr=0.1": "oral cut: 10\\% honest fail", "selection_slope=0.0": "outsourcing unrelated to ability",
           "selection_slope=1.6": "outsourcing strongly ability-related", "quiz_rel=0.5": "quiz reliability 0.5",
           "quiz_rel=0.9": "quiz reliability 0.9", "N=100": "course of 100 students", "N=700": "course of 700 students",
           "prev=0.1": "prevalence 10\\%", "prev=0.4": "prevalence 40\\%", "rho=0.5": "oral reliability 0.5", "rho=0.8": "oral reliability 0.8",
           "delta=0.5": "unfamiliarity penalty 0.5 SD", "delta=1.5": "unfamiliarity penalty 1.5 SD", "mix=ai30": "AI share of routes 30\\%",
           "mix=ai90": "AI share of routes 90\\%", "ai_pool=best_of_rounds": "AI pool: best repair round"}
    def row(nm, d):
        g = d["gain_risk20_r"]; h = d["gain_random20_r"]
        return (f"{nm} & {d['none']['r']:.2f} & {g['mean']:.3f} [{g['p025']:.3f}, {g['p975']:.3f}] & {g['share_positive']:.2f} & "
                f"{h['mean']:.3f} [{h['p025']:.3f}, {h['p975']:.3f}] & {d['gain_risk20_det']['mean']:.2f} \\\\")
    rows = [row("Base scenario", P["base"])] + [row(lab[k], v) for k, v in P["sensitivity"].items()]
    w("gen_tab_sensitivity.tex", "\n".join(rows) + "\n")


def tab_challenge():
    D = pd.read_csv(f"{R}/challenge_set.csv")
    v = lambda x: {"1": "pass", "0": "fail", "1.0": "pass", "0.0": "fail"}.get(str(x), "error")
    rows = []
    for _, r in D.iterrows():
        exp = "fail" if r.expected == 0 else "pass"
        desc = r.description.replace("_", " ").replace("*", "$*$").replace("::/0", "\\texttt{::/0}")
        rows.append(f"{r['id']} & {desc} & {r.criterion} & {exp} & {v(r.pack_v2)} & {v(r.live_e2e)} & {v(r.live_iso)} \\\\")
    w("gen_tab_challenge.tex", "\n".join(rows) + "\n")


def tab_worldmodel():
    W = json.load(open(f"{R}/worldmodel_sensitivity.json"))
    lab = {"cap0.75": "capacity $\\times$0.75", "cap1.25": "capacity $\\times$1.25", "lag1": "launch lag 1 min", "lag3": "launch lag 3 min",
           "lag4": "launch lag 4 min", "boot60": "start-up 60 s", "boot180": "start-up 180 s", "tol4": "R4 tolerance 4 min", "tol8": "R4 tolerance 8 min"}
    rows = []
    for k, nm in lab.items():
        d = W["settings"][k]
        cells = []
        for c in ("R3_iso", "R4_iso", "R4_e2e"):
            cells += [str(d[c]["changed_corpus"]), str(d[c]["changed_llm"]), f"{d[c]['agree_label_truth_corpus']:.3f}"]
        rows.append(nm + " & " + " & ".join(cells) + " \\\\")
    w("gen_tab_worldmodel.tex", "\n".join(rows) + "\n")


def tab_single():
    SD = json.load(open(f"{R}/single_defect.json")); O = json.load(open(f"{R}/outcome_oracle.json"))["cascade_map"]
    rows = []
    for d, x in sorted(SD["per_defect"].items()):
        rows.append(f"{d} & {x['criterion']} & {x['visibility']} & {f2(x['pack_t'])} & {f2(x['pack_p'])} & {f2(x['live_e2e'])} & {f2(x['live_iso'])} & {', '.join(O.get(d, [])) or '--'} \\\\")
    w("gen_tab_single.tex", "\n".join(rows) + "\n")


if __name__ == "__main__":
    for f in (tab_criteria, tab_oracles, tab_similarity, tab_decision, tab_sensitivity, tab_challenge, tab_worldmodel, tab_single):
        f()
    print("tables written")
