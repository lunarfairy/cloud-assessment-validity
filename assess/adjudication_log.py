"""Adjudication log for the LLM stress test.
Writes results/adjudication_log.csv: one row for every criterion verdict on which a static pack version and the
live probe disagree, or on which the live probe itself was overruled, for every deployable LLM submission
(round 0: pack v1 and v2; rounds 1-2: pack v2 only, v1 was not run there), with the adjudicated verdict, the
evidence used and the cause. Also writes results/adjudication_emulator.csv (templates the emulator deployed but
cfn-lint rejects, with lint codes). Adjudication rules (those of the first version's adjudication, applied unchanged; not fixed independently of the first version's counts):
  R4: the behavioural ramp is authoritative (met iff at most 1 minute above 85% CPU in the ramp, ev.hot_minutes).
  F1/F2 for ALB ingress restricted to private ranges: F2 (public reachability) violated; F1 (tier isolation)
      met, because the F1 probe's reachability test wrongly includes the load-balancer security group.
  Otherwise the isolating live probe verdict is authoritative; causes for pack v1 errors are classified from the
      template (parameter-referenced ASG sizes / policy target, omitted ALB Scheme, parameterised health-check path
      or list-form Fn::Sub in user data).
"""
import json, pickle, sys
import pandas as pd

E = pickle.load(open("results/llm/eval_r0_r1_r2.pkl", "rb"))


def res_of(t, typ):
    return [(k, v) for k, v in (t.get("Resources") or {}).items() if isinstance(v, dict) and v.get("Type") == typ]


def is_ref(x):
    return isinstance(x, dict) and ("Ref" in x or "Fn::FindInMap" in x or "Fn::If" in x)


def causes(t):
    c = []
    for _, r in res_of(t, "AWS::AutoScaling::AutoScalingGroup"):
        p = r.get("Properties", {})
        if any(is_ref(p.get(k)) for k in ("MinSize", "MaxSize", "HealthCheckGracePeriod")):
            c.append("parameter-referenced ASG size/grace period")
    for _, r in res_of(t, "AWS::AutoScaling::ScalingPolicy"):
        tt = (r.get("Properties", {}).get("TargetTrackingConfiguration") or {})
        if is_ref(tt.get("TargetValue")):
            c.append("parameter-referenced target value")
    for _, r in res_of(t, "AWS::ElasticLoadBalancingV2::LoadBalancer"):
        if "Scheme" not in (r.get("Properties") or {}):
            c.append("ALB Scheme omitted (defaults to internet-facing)")
    for _, r in res_of(t, "AWS::ElasticLoadBalancingV2::TargetGroup"):
        if is_ref((r.get("Properties") or {}).get("HealthCheckPath")):
            c.append("parameterised health-check path")
    s = json.dumps(t.get("Resources", {}))
    if '"Fn::Sub": [' in s:
        c.append("list-form Fn::Sub in user data")
    return "; ".join(sorted(set(c))) or "unclassified"


rows, emu = [], []
for rk, R in (("E0", 0), ("E1", 1), ("E2", 2)):
    for e in E[rk]:
        if e.get("deploy") == "CREATE_COMPLETE" and not e.get("real_deployable"):
            emu.append({"sid": e["sid"], "round": R, "lint_errors": " ".join(sorted(set(str(x) for x in e.get("lint_E") or [])))})
        if not (e.get("real_deployable") and e.get("deploy") == "CREATE_COMPLETE"):
            continue
        hm = (e.get("ev_iso") or {}).get("hot_minutes")
        alb_private = all(e["iso"].get(k) == 0 for k in ("F1", "F2")) and e["pack"].get("F1") == 1
        for c in e["iso"]:
            live, v2 = e["iso"][c], e["pack"].get(c)
            v1 = e.get("pack_v1", {}).get(c) if R == 0 else None
            adj, rule, cause = live, "isolating live probe", ""
            if c == "R4":
                adj, rule = int(hm is not None and hm <= 1), f"behavioural ramp: {hm} min above 85% CPU"
            if alb_private and c in ("F1", "F2"):
                adj = 1 if c == "F1" else 0
                rule = "ALB ingress limited to private ranges: F2 violated; F1 probe flaw (includes ALB SG)"
            flags = []
            if v1 is not None and v1 != adj: flags.append("pack_v1_error")
            if v2 != adj: flags.append("pack_v2_error")
            if live != adj: flags.append("live_probe_error")
            if not flags:
                continue
            if "pack_v1_error" in flags and "pack_v2_error" not in flags:
                cause = causes(e["template"])
            elif "pack_v2_error" in flags and c == "R4":
                cause = "R4 proxy rule (MaxSize threshold) sufficient but not necessary"
            elif alb_private:
                cause = "no pack rule tests ALB internet ingress; F1 probe includes ALB security group"
            rows.append({"sid": e["sid"], "model": e["model"], "round": R, "criterion": c, "pack_v1": v1, "pack_v2": v2,
                         "live_isolating": live, "live_end_to_end": e["e2e"].get(c), "adjudicated": adj,
                         "errors": "+".join(flags), "adjudication_rule": rule, "cause": cause})
df = pd.DataFrame(rows); df.to_csv("results/adjudication_log.csv", index=False)
pd.DataFrame(emu).to_csv("results/adjudication_emulator.csv", index=False)
n0 = sum(len(e["iso"]) for e in E["E0"] if e.get("real_deployable") and e.get("deploy") == "CREATE_COMPLETE")
summ = {"r0_criterion_verdicts": n0,
        "r0_pack_v1_errors": int(df[(df["round"] == 0)].errors.str.contains("pack_v1").sum()),
        "r0_pack_v1_error_subs": int(df[(df["round"] == 0) & df.errors.str.contains("pack_v1")].sid.nunique()),
        "r0_pack_v2_errors": int(df[(df["round"] == 0)].errors.str.contains("pack_v2").sum()),
        "all_rounds_pack_v2_errors": int(df.errors.str.contains("pack_v2").sum()),
        "live_probe_errors": int(df.errors.str.contains("live_probe").sum()),
        "emulator_false_accepts": len(emu)}
json.dump(summ, open("results/adjudication_summary.json", "w"), indent=1)
print(json.dumps(summ))
