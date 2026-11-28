"""Synthetic cohort: latent abilities, defect sampling and integrity scenarios.

Each student i has pillar abilities theta_i (Functional, Security, Reliability, Cost; correlation 0.6),
a process-discipline score pi_i (drives deploy-time defects; correlation 0.4 with general ability) and an
understanding score U_i (what an oral defence samples; correlation with mean ability set by `rho_u`).
P(defect d) = logistic(a * (b_d - ability) + c), where ability is the pillar ability for V1/V2/V4 defects
and a mix of pillar ability and discipline for V3 defects. Mutually exclusive alternatives keep one draw.
The student's *counterfactual unaided submission* (defects drawn from their own abilities) defines the
decision target tau_i for every student, including those who submit work they did not author.
"""
import numpy as np
import spec

A_SLOPE, C_INTERCEPT = 1.0, -2.75


def draw_abilities(n, rng, rho_pillar=0.6, rho_disc=0.4, rho_u=0.8):
    k = 4
    C = np.full((k, k), rho_pillar); np.fill_diagonal(C, 1.0)
    th = rng.multivariate_normal(np.zeros(k), C, size=n)
    g = th.mean(axis=1) / np.sqrt((1 + (k - 1) * rho_pillar) / k)        # standardised general ability
    disc = rho_disc * g + np.sqrt(1 - rho_disc ** 2) * rng.standard_normal(n)
    U = rho_u * g + np.sqrt(1 - rho_u ** 2) * rng.standard_normal(n)
    return th, disc, U, g


def sample_defects(theta_row, disc, rng):
    pidx = {p: i for i, p in enumerate(spec.PILLARS)}
    chosen = set()
    for dd in spec.DEFECT_IDS:
        crit, vis, pillar, b, _ = spec.DEFECTS[dd]
        ab = theta_row[pidx[pillar]]
        if vis == "V3":
            ab = 0.5 * ab + 0.5 * disc
        p = 1.0 / (1.0 + np.exp(-(A_SLOPE * (b - ab) + C_INTERCEPT)))
        if rng.random() < p:
            chosen.add(dd)
    for grp in spec.EXCLUSIVE:
        hit = sorted(chosen & grp)
        if len(hit) > 1:
            keep = hit[int(rng.integers(len(hit)))]
            chosen -= set(hit) - {keep}
    return chosen


def truth_score(defects):
    t = spec.truth_from_defects(defects)
    return sum(t.values())
