"""Protocol sizing for the two proposed human studies and the oral-defence G/D study.
Reproduces the "protocol" block of results/summary.json exactly.  Pure analytic or small Monte Carlo; no data.
(1) Study A (concurrent/extrapolation): Fisher-z 95% CI half-width of r; power of the Steiger (1980) test of two
    dependent correlations sharing a variable (Meng, Rosenthal & Rubin 1992 form) for r1=0.75, r2=0.62, r12=0.80.
(2) Study B (authorship-swap defence experiment): AUC implied by a standardised defence-score shift delta at
    defence reliability rho (unpaired normal approximation); Hanley-McNeil 95% CI half-width at AUC=0.70;
    paired-design CI half-width of the mean within-student shift delta.
(3) Defence D-study: generalisability coefficient for n_r examiners x n_q questions under the assumed variance
    components (person 1.0, person x rater 0.15, person x question 0.5, residual 0.6; Brennan 2001 notation).
"""
import json, sys
import numpy as np
from scipy.stats import norm as N_


def hw(r, n):
    z = np.arctanh(r); se = 1 / np.sqrt(n - 3)
    return (np.tanh(z + 1.96 * se) - np.tanh(z - 1.96 * se)) / 2


def power_dep(n, r1=0.75, r2=0.62, r12=0.80, reps=3000, seed=5):
    rng = np.random.default_rng(seed)
    C = np.array([[1, r1, r2], [r1, 1, r12], [r2, r12, 1]]); L_ = np.linalg.cholesky(C); hit = 0
    for _ in range(reps):
        X = rng.standard_normal((n, 3)) @ L_.T; R = np.corrcoef(X.T); a, b, c = R[0, 1], R[0, 2], R[1, 2]
        rm2 = (a * a + b * b) / 2; f = min((1 - c) / (2 * (1 - rm2)), 1); h = (1 - f * rm2) / (1 - rm2)
        z = (np.arctanh(a) - np.arctanh(b)) * np.sqrt((n - 3) / (2 * (1 - c) * h))
        hit += abs(z) > 1.96
    return hit / reps


def hm_se(auc, n1, n0):
    q1 = auc / (2 - auc); q2 = 2 * auc * auc / (1 + auc)
    return np.sqrt((auc * (1 - auc) + (n1 - 1) * (q1 - auc ** 2) + (n0 - 1) * (q2 - auc ** 2)) / (n1 * n0))


def auc_of(delta, rho):
    return float(N_.cdf(delta / np.sqrt(2 * (1 / rho))))


def delta_hw(n, rho):
    return 1.96 * np.sqrt(2 * (1 - rho) / rho) / np.sqrt(n)


def g_coef(n_r, n_q, vp=1.0, vpr=0.15, vpq=0.5, vres=0.6):
    return vp / (vp + vpr / n_r + vpq / n_q + vres / (n_r * n_q))


def compute():
    ns = [60, 80, 100, 120, 150, 200, 250, 300]
    HW = {n: {r: round(hw(r, n), 3) for r in (0.5, 0.6, 0.7, 0.8)} for n in ns}
    PW = {n: round(power_dep(n), 3) for n in (80, 100, 120, 150, 200, 250)}
    AUC = {(d, r): round(auc_of(d, r), 3) for d in (0.5, 1.0, 1.5) for r in (0.6, 0.8)}
    SE_AUC = {n: round(1.96 * hm_se(0.70, n, n), 3) for n in (40, 60, 80, 100, 120, 150)}
    DHW = {n: {r: round(delta_hw(n, r), 3) for r in (0.5, 0.6, 0.8)} for n in (40, 60, 80, 100)}
    GD = {(nr, nq): round(g_coef(nr, nq), 3) for nr in (1, 2) for nq in (3, 4, 6, 8)}
    P = {"ci_halfwidth_r": HW, "power_dependent_corr": PW, "auc_by_delta_rho": {f"{k[0]}_{k[1]}": v for k, v in AUC.items()},
         "auc_ci_halfwidth_at_0.70": SE_AUC, "delta_ci_halfwidth_paired": DHW,
         "viva_g_coefficients": {f"{k[0]}r_{k[1]}q": v for k, v in GD.items()}}
    return json.loads(json.dumps(P))


def kappa_halfwidth(n=150, prev=0.2, kappa=0.7, reps=4000, seed=9):
    """Monte Carlo 95% half-width of Cohen's kappa between automated verdict and expert consensus for one binary
    criterion with violation prevalence prev, both margins equal, at true kappa."""
    rng = np.random.default_rng(seed)
    p = prev; po = kappa * (1 - (p * p + (1 - p) ** 2)) + (p * p + (1 - p) ** 2)
    p11 = (po - (1 - 2 * p)) / 2; p10 = p01 = p - p11; p00 = 1 - p11 - 2 * p10
    ks = []
    for _ in range(reps):
        c = rng.multinomial(n, [p11, p10, p01, p00]); a, b = c[0] + c[1], c[0] + c[2]
        po_ = (c[0] + c[3]) / n; pe = (a * b + (n - a) * (n - b)) / n ** 2
        ks.append((po_ - pe) / (1 - pe) if pe < 1 else 1.0)
    lo, hi = np.quantile(ks, [0.025, 0.975]); return float((hi - lo) / 2)


def revision_block():
    return {"kappa_halfwidth_n150_k0.7": {str(p): round(kappa_halfwidth(prev=p), 3) for p in (0.09, 0.15, 0.25, 0.41)},
            "kappa_halfwidth_n300_k0.7": {str(p): round(kappa_halfwidth(n=300, prev=p), 3) for p in (0.09, 0.15, 0.25, 0.41)}}


if __name__ == "__main__":
    P = compute()
    json.dump(P, open("results/protocol_sizing.json", "w"), indent=1)
    ref = json.load(open("results/summary.json"))["protocol"]
    ok = P == ref
    print("matches summary.json protocol block:", ok)
    json.dump(revision_block(), open("results/protocol_sizing_revision.json", "w"), indent=1)
    sys.exit(0 if ok else 1)
