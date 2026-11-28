"""Decision inference: sampled oral defence, deterrence and staff cost, using per-submission layer outcomes.

Pools (built by analyse.py from the measured layer outcomes):
  honest  : rows with student attributes (g, U) and tau = truth score of their own submission
  nonauth : copier rows with student attributes (g, U, tau from the counterfactual unaided submission)
  sub_*   : submission-outcome pools for each non-authored route (ai, contract, copy_naive, copy_adapted)
Each submission-outcome row carries A (automated live score 0-16), prov_ok (binding checks pass), simflag
(probability of a similarity flag).

Viva model: V = U - delta * nonauthor + e, e ~ N(0, (1 - rho) / rho), with U standardised. The cut is set
so that the honest false-referral rate equals `fr` (default 5%) at the population level: cut = z_fr / sqrt(rho).
A non-verified viva or a failed binding check triggers a referral (full integrity interview); a referred
non-author's mark is replaced by a supervised re-assessment (tau); a referred honest student is cleared.
"""
import numpy as np
from scipy.stats import norm

MIN = dict(manual_live=15.0, viva=15.0, referral=45.0)    # staff minutes per event (assumptions, varied)


def _draw(pool, idx):
    return {k: v[idx] for k, v in pool.items()}


def simulate(P, N=300, reps=1000, prev=0.25, mix=None, s=0.2, target="random", rho=0.6, delta=1.0, fr=0.05,
             sim_gate=True, seed=1, selection_slope=0.8, quiz_rel=0.7, minutes=None,
             process_q=1.0, process_fs=0.0, return_reps=False, pools_override=None,
             subgroup_frac=0.0, subgroup_oral_shift=0.0, subgroup_quiz_shift=0.0, reassess_sd=0.0, extra_outputs=False):
    """Return dict of metrics averaged over replicates for a fixed non-author prevalence `prev`.
    process_q : probability that the integrity process correctly finds against a referred non-author (else the
                automated mark stands); process_fs : probability that a referred honest student is wrongly sanctioned
                (mark set to 0). Defaults (1, 0) reproduce the accurate-process model of the first version exactly.
    return_reps : also return the per-replicate (per-course) values of every metric.
    subgroup_frac / subgroup_oral_shift / subgroup_quiz_shift : a random share of students whose oral-defence score
                and/or quiz score is shifted downward (SD units) independently of authorship (construct-irrelevant bias).
    reassess_sd : SD of noise on the reassessed mark of a found non-author (mark = clip(tau + N(0, sd), 0, 16)).
    extra_outputs : also report r(mark, g), r(mark, U), r(quiz, tau) and subgroup burden/false referral.
    All new features draw from a separate generator, so results with their defaults are unchanged."""
    rng = np.random.default_rng(seed)
    rng2 = np.random.default_rng([seed, 7777])
    mix = mix or {"ai": 0.6, "contract": 0.15, "copy_adapted": 0.15, "copy_naive": 0.10}
    minutes = minutes or MIN
    routes = list(mix); wts = np.array([mix[r] for r in routes]); wts = wts / wts.sum()
    sd_e = np.sqrt((1 - rho) / rho)
    cut = norm.ppf(fr) / np.sqrt(rho)
    H = P["honest"]
    burden = np.zeros(5); bcount = np.zeros(5)
    out = {k: [] for k in ["acc_auto", "acc_policy", "rmse_auto", "rmse_policy", "r_auto", "r_policy", "det_rate",
                           "false_ref_rate", "vivas", "referrals", "staff_min", "nonauth_frac", "inflation",
                           "found_rate", "wrongful_sanction_rate", "r_policy_g", "r_policy_U", "r_quiz_tau",
                           "sub_viva_rate", "sub_false_ref", "nonsub_viva_rate", "nonsub_false_ref",
                           "honest_examined_fail", "false_pass", "false_fail", "ppv_referral"]}
    qfail = np.zeros(5); qexam = np.zeros(5)
    for _ in range(reps):
        # who is a non-author: higher propensity at lower general ability
        gH = H["g"]
        hid = rng.integers(len(gH), size=N)
        g = gH[hid].copy(); U = H["U"][hid].copy(); tau = H["tau"][hid].copy(); A = H["A"][hid].copy()
        prov_ok = H["prov_ok"][hid].copy(); simp = H["simflag"][hid].copy()
        w = np.exp(-selection_slope * g); pi = np.clip(prev * w / w.mean(), 0, 1)
        nonauth = rng.random(N) < pi
        k = int(nonauth.sum())
        if k:
            # a non-author keeps their own ability, understanding and counterfactual unaided score (tau);
            # only the submitted work (and hence A, provenance and similarity) comes from the route's pool
            r_ = rng.choice(len(routes), size=k, p=wts)
            Ak, pk, sk = np.empty(k), np.empty(k, bool), np.empty(k)
            for j, rt in enumerate(routes):
                m = r_ == j
                if m.any():
                    pool = P["sub_" + rt]; ix = rng.integers(len(pool["A"]), size=int(m.sum()))
                    Ak[m], pk[m], sk[m] = pool["A"][ix], pool["prov_ok"][ix], pool["simflag"][ix]
            A[nonauth], prov_ok[nonauth], simp[nonauth] = Ak, pk, sk
        simflag = (rng.random(N) < simp) if sim_gate else np.zeros(N, bool)
        sub = (rng2.random(N) < subgroup_frac) if subgroup_frac > 0 else np.zeros(N, bool)
        # sampling for the oral defence
        nv = int(round(s * N))
        if target == "random":
            sel = np.zeros(N, bool); sel[rng.choice(N, nv, replace=False)] = True
        else:   # half random, half by discrepancy between automated score and an in-course supervised quiz
            Q = np.sqrt(quiz_rel) * U + np.sqrt(1 - quiz_rel) * rng.standard_normal(N)
            Q = Q - subgroup_quiz_shift * sub
            z = (A - A.mean()) / (A.std() + 1e-9) - Q
            sel = np.zeros(N, bool)
            n_t = nv // 2
            sel[np.argsort(-z)[:n_t]] = True
            rest = np.flatnonzero(~sel)
            sel[rng.choice(rest, nv - n_t, replace=False)] = True
        V = U - delta * nonauth + sd_e * rng.standard_normal(N) - subgroup_oral_shift * sub
        viva_fail = sel & (V < cut)
        referred = viva_fail | (~prov_ok) | simflag
        detected = referred & nonauth
        found = detected
        if process_q < 1.0:
            found = detected & (rng.random(N) < process_q)
        wrong = np.zeros(N, bool)
        if process_fs > 0.0:
            wrong = referred & ~nonauth & (rng.random(N) < process_fs)
        reas = tau if reassess_sd <= 0 else np.clip(tau + reassess_sd * rng2.standard_normal(N), 0, 16)
        G = np.where(found, reas, A)
        G = np.where(wrong, 0.0, G)
        passed_true = tau >= 8
        out["acc_auto"].append(np.mean((A >= 8) == passed_true))
        out["acc_policy"].append(np.mean((G >= 8) == passed_true))
        out["rmse_auto"].append(np.sqrt(np.mean((A - tau) ** 2)))
        out["rmse_policy"].append(np.sqrt(np.mean((G - tau) ** 2)))
        out["r_auto"].append(np.corrcoef(A, tau)[0, 1]); out["r_policy"].append(np.corrcoef(G, tau)[0, 1])
        out["det_rate"].append(detected.sum() / max(1, nonauth.sum()))
        out["false_ref_rate"].append((referred & ~nonauth).sum() / max(1, (~nonauth).sum()))
        out["vivas"].append(sel.sum()); out["referrals"].append(referred.sum())
        out["staff_min"].append(sel.sum() * minutes["viva"] + referred.sum() * minutes["referral"])
        out["nonauth_frac"].append(nonauth.mean())
        out["inflation"].append(np.mean(A[nonauth] - tau[nonauth]) if k else np.nan)
        out["found_rate"].append(found.sum() / max(1, nonauth.sum()))
        out["wrongful_sanction_rate"].append(wrong.sum() / max(1, (~nonauth).sum()))
        if extra_outputs:
            Qx = Q if target != "random" else (np.sqrt(quiz_rel) * U + np.sqrt(1 - quiz_rel) * rng2.standard_normal(N) - subgroup_quiz_shift * sub)
            out["r_policy_g"].append(np.corrcoef(G, g)[0, 1]); out["r_policy_U"].append(np.corrcoef(G, U)[0, 1])
            out["r_quiz_tau"].append(np.corrcoef(Qx, tau)[0, 1])
            hs, hn = sub & ~nonauth, ~sub & ~nonauth
            out["sub_viva_rate"].append((sel & hs).sum() / max(1, hs.sum())); out["nonsub_viva_rate"].append((sel & hn).sum() / max(1, hn.sum()))
            out["sub_false_ref"].append((referred & hs).sum() / max(1, hs.sum())); out["nonsub_false_ref"].append((referred & hn).sum() / max(1, hn.sum()))
            he = sel & ~nonauth
            out["honest_examined_fail"].append((viva_fail & ~nonauth).sum() / max(1, he.sum()) if he.any() else np.nan)
            out["false_pass"].append(np.mean((G >= 8) & (tau < 8))); out["false_fail"].append(np.mean((G < 8) & (tau >= 8)))
            out["ppv_referral"].append((referred & nonauth).sum() / referred.sum() if referred.any() else np.nan)
            qq_ = np.clip(np.searchsorted(np.quantile(gH, [0.2, 0.4, 0.6, 0.8]), g), 0, 4)
            for k_ in range(5):
                m_ = he & (qq_ == k_); qexam[k_] += m_.sum(); qfail[k_] += (viva_fail & m_).sum()
        q = np.clip(np.searchsorted(np.quantile(gH, [0.2, 0.4, 0.6, 0.8]), g), 0, 4)
        for qq in range(5):
            m = (q == qq) & ~nonauth
            burden[qq] += (sel & m).sum() ; bcount[qq] += m.sum()
    res = {k: float(np.nanmean(v)) for k, v in out.items()}
    res["viva_rate_honest_by_ability_quintile"] = (burden / np.maximum(bcount, 1)).tolist()
    if extra_outputs:
        res["honest_examined_fail_by_quintile"] = (qfail / np.maximum(qexam, 1)).tolist()
    if return_reps:
        res["reps"] = {k: [float(x) for x in v] for k, v in out.items()}
    return res


def detection_prob(rho, delta, fr=0.05, U_mean_nonauth=0.0):
    """Analytic probability that a sampled non-author fails the viva."""
    cut = norm.ppf(fr) / np.sqrt(rho)
    sd = np.sqrt(1 + (1 - rho) / rho)
    return float(norm.cdf((cut - (U_mean_nonauth - delta)) / sd))


def equilibrium_prevalence(P, s, rho, delta, fr=0.05, base_prev=0.25, F=1.0, route_A=None, iters=60, seed=3,
                           prov_detect=0.0):
    """Rational-choice deterrence model (Becker 1968; Allingham-Sandmo 1972).
    Student i outsources iff  b_i - p * F * (1 + b_i) > c_i, where b_i = (A_route - tau_i)/16 is the
    expected mark gain, p the probability of detection, F the sanction in units of the assignment mark,
    and c_i ~ Exponential(lam) a private moral/effort cost. lam is calibrated so that prevalence equals
    base_prev when p = 0. Returns prevalence at sampling rate s."""
    rng = np.random.default_rng(seed)
    tau = P["honest"]["tau"]
    A_route = route_A if route_A is not None else float(np.mean(P["sub_ai"]["A"]))
    b = np.clip((A_route - tau) / 16.0, 0, None)
    c_unit = rng.exponential(1.0, size=(200, len(tau)))
    lo, hi = 1e-4, 1e4
    for _ in range(iters):   # calibrate lam (scale of c) at p = 0
        lam = np.sqrt(lo * hi)
        prev0 = np.mean(b[None, :] > c_unit * lam)
        if prev0 > base_prev:
            lo = lam
        else:
            hi = lam
    p = 1 - (1 - s * detection_prob(rho, delta, fr)) * (1 - prov_detect)
    net = b - p * F * (1 + b)
    return float(np.mean(net[None, :] > c_unit * lam)), p, lam
