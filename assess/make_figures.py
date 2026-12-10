"""Generate manuscript figures (Fig. 1-4). Reads only result files written by the analysis scripts."""
import json, os, pickle
import numpy as np, pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
from matplotlib.gridspec import GridSpec, GridSpecFromSubplotSpec

plt.rcParams.update({"font.size": 8, "axes.titlesize": 8, "axes.labelsize": 7, "xtick.labelsize": 6, "ytick.labelsize": 6,
                     "legend.fontsize": 6, "font.family": "sans-serif", "pdf.fonttype": 42})
OUT = os.environ.get("FIG_OUT", "figs"); os.makedirs(OUT, exist_ok=True)
B = json.load(open("results/summary.json"))
COLR = {"random": "#636363", "risk": "#d95f02"}
MODEL_COL = {"haiku": "#8da0cb", "sonnet": "#66a61e", "opus": "#e7298a"}


def letter(ax, s):
    ax.text(-0.12, 1.06, s, transform=ax.transAxes, fontsize=10, fontweight="bold", va="bottom", ha="left")


def clean(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)


def fig1():
    fig, ax = plt.subplots(figsize=(7.0, 2.8)); ax.set_xlim(-1, 101); ax.set_ylim(0, 42); ax.axis("off")
    boxes = [(0, 13, 15.8, 16, "Submission:\ntemplate,\nparameter file,\ndeployed stack", "#f0f0f0"),
             (19.2, 23, 19.6, 15, "L1 Static policy:\nvendor checks,\ncourse pack", "#deebf7"),
             (19.2, 1, 19.6, 18, "L2 Deployed system:\ncfn-lint gate,\ndescribe-only role,\nscoped probe role\n(emulated here)", "#c6dbef"),
             (42.2, 12, 16.8, 17, "L3 Binding:\nissued values,\nnormalised\nsimilarity", "#9ecae1"),
             (63, 23, 15, 15, "Sampling:\nrandom or\nrisk-targeted", "#fdd0a2"),
             (63, 2, 15, 15, "L4 Oral\ndefence:\n10 min,\nsampled only", "#fdae6b"),
             (82, 13, 18, 16, "Mark, or referral\nto integrity\nprocess", "#f0f0f0")]
    for x, y, w, h, t, c in boxes:
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.4,rounding_size=1.2", fc=c, ec="#555555", lw=0.8))
        ax.text(x + w / 2, y + h / 2, t, ha="center", va="center", fontsize=6.6)
    for (x0, y0, x1, y1) in [(16.3, 22, 18.7, 30), (16.3, 20, 18.7, 10), (39.3, 30, 41.7, 24), (39.3, 10, 41.7, 16),
                             (59.5, 24, 62.5, 30), (59.5, 19, 81.5, 21), (70.5, 22.5, 70.5, 17.5), (78.5, 10, 81.5, 16)]:
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0), arrowprops=dict(arrowstyle="-|>", color="#555555", lw=0.8))
    ax.text(50, 41.3, "Automated for every student (L1-L3); human judgement in the sampled oral defence (L4) and the integrity process",
            ha="center", va="center", fontsize=7, color="#333333")
    fig.savefig(f"{OUT}/fig1_architecture.pdf", bbox_inches="tight"); plt.close(fig)


def fig2():
    O = json.load(open("results/outcome_oracle.json"))
    LAB = {"CK": "Checkov\n(mapped)", "PACK_T": "Pack:\ntemplate", "PACK_P": "Pack: +\nparameters", "L2_E2E": "Emulated:\nend-to-end", "L2_ISO": "Emulated:\nisolating"}
    VL = {"V1": "V1 literal", "V2": "V2 relational", "V3": "V3 deploy-time", "V4": "V4 behavioural"}
    vis = B["scoring_bound"]["visibility"]; layers = list(LAB)
    M = np.array([[vis[v][L] for L in layers] for v in VL])
    fig, axs = plt.subplots(1, 2, figsize=(7.0, 2.9), gridspec_kw={"width_ratios": [2.2, 1.15]})
    ax = axs[0]; im = ax.imshow(M, cmap="Blues", vmin=0, vmax=1, aspect="auto")
    for i in range(4):
        for j in range(5):
            ax.text(j, i, f"{M[i, j]:.2f}", ha="center", va="center", fontsize=7, color="white" if M[i, j] > 0.6 else "black")
    ax.set_xticks(range(5)); ax.set_xticklabels([LAB[L] for L in layers]); ax.set_yticks(range(4))
    ax.set_yticklabels([f"{VL[v]} (n={vis[v]['n']})" for v in VL], fontsize=7)
    ax.set_title("Static layers miss deploy-time and behavioural defects", loc="left")
    cb = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02); cb.set_label("defect instances whose criterion failed", fontsize=6); letter(ax, "a")
    ax = axs[1]; Ls = ["PACK_P", "L2_E2E", "L2_ISO"]; y = np.arange(3)
    lab = [O["layers"][L]["truth"]["criterion_agreement"] for L in Ls]; out = [O["layers"][L]["truth_outcome"]["criterion_agreement"] for L in Ls]
    for yy, a, b in zip(y, lab, out):
        ax.plot([a, b], [yy, yy], color="#bdbdbd", lw=1.5, zorder=1)
    ax.scatter(lab, y, color="#2171b5", s=18, zorder=2, label="label (root-cause) oracle")
    ax.scatter(out, y, color="#e6550d", marker="s", s=18, zorder=2, label="outcome oracle")
    ax.set_yticks(y); ax.set_yticklabels([LAB[L].replace("\n", " ") for L in Ls]); ax.invert_yaxis(); ax.set_xlim(0.89, 1.008)
    ax.set_xlabel("criterion verdicts agreeing with oracle"); ax.set_title("Probe agreement depends on the oracle", loc="left")
    ax.legend(frameon=False, loc="center left", bbox_to_anchor=(0.0, 0.73)); clean(ax); letter(ax, "b")
    fig.tight_layout(); fig.savefig(f"{OUT}/fig2_scoring.pdf", bbox_inches="tight"); plt.close(fig)


def fig3():
    A = json.load(open("results/ablation/ablation_summary.json")); agg = pd.DataFrame(A["agg"])
    LA = pd.read_csv("results/ablation/llm_arms_long.csv")
    init = LA[(LA.arm == "original") & (LA["round"] == 0)].set_index(["model", "student"])
    fin = {arm: LA[(LA.arm == arm) & (LA["round"] == 2)].set_index(["model", "student"]) for arm in ("original", "replicate", "no-vendor")}
    ARM = {"original": "original feedback", "replicate": "replicate", "no-vendor": "without vendor findings"}
    fig = plt.figure(figsize=(7.0, 2.6)); gs = GridSpec(1, 2, width_ratios=[3, 1.3], wspace=0.28, figure=fig)
    inner = GridSpecFromSubplotSpec(1, 3, subplot_spec=gs[0], wspace=0.08); axs = [fig.add_subplot(inner[i]) for i in range(3)]
    for ai, arm in enumerate(ARM):
        ax = axs[ai]
        for m in ("haiku", "sonnet", "opus"):
            d = agg[(agg.arm == arm) & (agg.model == m)].sort_values("round")
            ax.plot(d["round"], d.dep, "-o", color=MODEL_COL[m], ms=3, lw=1.2)
            if ai == 2:
                ax.text(2.12, d.dep.values[-1] + {"opus": 0.3, "sonnet": -0.3, "haiku": -0.4}[m], m, color=MODEL_COL[m], fontsize=6, va="center")
        ax.set_xticks([0, 1, 2]); ax.set_xticklabels(["initial", "rep. 1", "rep. 2"]); ax.set_ylim(-0.5, 10.8); ax.set_xlim(-0.25, 2.25 if ai < 2 else 2.75)
        ax.set_title(ARM[arm], loc="left", fontsize=7)
        if ai == 0:
            ax.set_ylabel("deployable (lint + emulator, of 10)")
        else:
            ax.set_yticklabels([])
        clean(ax)
    letter(axs[0], "a")
    ax = fig.add_subplot(gs[1]); rng = np.random.default_rng(3)
    for ai, arm in enumerate(ARM):
        dlt = fin[arm].live - init.live
        for m in ("haiku", "sonnet", "opus"):
            v = dlt.xs(m, level=0).values; ax.scatter(ai + rng.uniform(-0.22, 0.22, len(v)), v, s=8, color=MODEL_COL[m], alpha=0.8, lw=0)
        ax.hlines(np.median(dlt), ai - 0.3, ai + 0.3, color="black", lw=1.2)
    ax.axhline(0, color="#9e9e9e", lw=0.8); ax.set_xticks([0, 1, 2]); ax.set_xticklabels(["original", "replicate", "without\nvendor"])
    ax.set_ylabel("final minus initial live score"); ax.set_title("Change per trajectory", loc="left", fontsize=7); clean(ax); letter(ax, "b")
    fig.savefig(f"{OUT}/fig3_llm.pdf", bbox_inches="tight"); plt.close(fig)


def fig4():
    G = pd.read_csv("results/decision_grid_bands.csv"); EQ = pd.DataFrame(B["deterrence"])
    DX = json.load(open("results/decision_extra.json")); LH = pd.DataFrame(DX["lhs"]["points"])
    EX = json.load(open("results/misc_revision.json"))["decision_extra_outputs"]
    fig, axs = plt.subplots(2, 3, figsize=(7.0, 4.6)); axs = axs.ravel()
    for tg, lab in (("random", "random"), ("risk", "risk-targeted")):
        g = G[G.target == tg].sort_values("s"); x = g.s * 100
        for ax, m in ((axs[0], "det_rate"), (axs[1], "r_policy")):
            ax.fill_between(x, g[m + "_lo"], g[m + "_hi"], color=COLR[tg], alpha=0.15, lw=0); ax.plot(x, g[m], "-o", color=COLR[tg], ms=2.5, lw=1.2)
        axs[0].text(x.values[-1] + (0 if tg == "random" else 2), g.det_rate.values[-1] + (0.05 if tg == "random" else 0.04), lab, color=COLR[tg],
                    fontsize=6, ha="right" if tg == "random" else "left")
        axs[3].plot(x, g.staff_min / 300 * 100 / 60, "-o", color=COLR[tg], ms=2.5, lw=1.2)
    axs[0].set_ylim(0, 0.7); axs[0].set_title("Detection rises slowly", loc="left"); axs[0].set_ylabel("non-authors referred")
    axs[1].axhline(0.439, color="#9e9e9e", ls="--", lw=0.8); axs[1].text(55, 0.45, "automated mark only", fontsize=6, color="#757575")
    axs[1].set_ylim(0.35, 0.9); axs[1].set_title("Agreement with unaided score", loc="left"); axs[1].set_ylabel(r"corr(mark, $\tau$)")
    q = np.arange(1, 6)
    for nm, col, lab in (("random20", COLR["random"], "20% random"), ("risk20", COLR["risk"], "20% risk-targeted"), ("universal", "#1f78b4", "universal")):
        axs[2].plot(q, np.array(EX[nm]["honest_examined_fail_by_quintile"]) * 100, "-o", color=col, ms=2.5, lw=1.2, label=lab)
    axs[2].set_xticks(q); axs[2].set_xticklabels(["1\nlowest", "2", "3", "4", "5\nhighest"]); axs[2].set_xlabel("ability quintile (honest students)")
    axs[2].set_ylabel("examined honest students\nfailing the defence (%)"); axs[2].set_title("False failures by ability", loc="left"); axs[2].legend(frameon=False)
    axs[3].axhline(25, color="#9e9e9e", ls="--", lw=0.8); axs[3].text(30, 26.5, "manual live verification", fontsize=6, color="#757575")
    axs[3].set_ylabel("staff hours per 100 students"); axs[3].set_title("Staff time", loc="left")
    sc = axs[4].scatter(LH.selection_slope, LH.gain_r, c=LH.ai_share, cmap="viridis", s=6, lw=0); axs[4].axhline(0, color="#9e9e9e", lw=0.8)
    axs[4].set_xlabel("selection slope (outsourcing vs ability)"); axs[4].set_ylabel(r"paired gain in corr(mark, $\tau$)")
    axs[4].set_title("Gain > 0 in all 300 scenarios", loc="left"); cb = fig.colorbar(sc, ax=axs[4], fraction=0.05, pad=0.02); cb.set_label("AI share of routes", fontsize=6)
    for Fv, ls in ((0.5, ":"), (1.0, "-"), (2.0, "--")):
        e = EQ[EQ.F == Fv].sort_values("s"); axs[5].plot(e.s * 100, e.prev * 100, ls, color="#1b9e77", lw=1.2, label=f"sanction {Fv:g}")
    axs[5].legend(frameon=False, fontsize=6)
    axs[5].set_ylabel("non-author prevalence (%)"); axs[5].set_title("Stylised deterrence", loc="left"); axs[5].set_xlim(-3, 103)
    for i in (0, 1, 3, 5):
        axs[i].set_xlabel("students given an oral defence (%)")
        if i != 5:
            axs[i].set_xlim(-3, 103)
    for i, ax in enumerate(axs):
        clean(ax); letter(ax, "abcdef"[i])
    fig.tight_layout(); fig.savefig(f"{OUT}/fig4_decision.pdf", bbox_inches="tight"); plt.close(fig)


if __name__ == "__main__":
    fig1(); fig2(); fig3(); fig4(); print("figures written")
