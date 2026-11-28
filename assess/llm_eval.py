"""Frozen evaluation harness for LLM-written submissions.
eval_one(text, model, student, round) -> record with parse result, emulator normalisation, pack v2 (with and without
parameter file), cfn-lint errors on the as-submitted template, emulator deployment, snapshot, end-to-end and isolating
probes and provenance; finalize() applies the deployability rule (parsed, no cfn-lint error, CREATE_COMPLETE).
CLI: python assess/llm_eval.py <raw.json> <tag> <out.pkl>  (raw.json: list of {model, student, round, text})"""
import json, os, pickle, sys, traceback, warnings, logging
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
os.environ.update(AWS_ACCESS_KEY_ID="testing", AWS_SECRET_ACCESS_KEY="testing", AWS_DEFAULT_REGION="us-east-1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import yaml, boto3
from moto import mock_aws
import spec, static, live, llmsub


def cfnlint_errors(path):
    from cfnlint.api import lint, ManualArgs
    ms = lint(open(path).read(), config=ManualArgs(regions=["us-east-1"]))
    return [(m.rule.id, str(m.message)[:160]) for m in ms if m.rule.id.startswith("E")]


def eval_one(it, tag, ydir="llm_yaml"):
    p = spec.issue_params(it["student"]); sid = f'{it["model"].split("-")[1]}_{it["student"]}_r{it["round"]}'
    r = {"sid": sid, "model": it["model"], "student": it["student"], "round": it["round"]}
    t0_, dp, err = llmsub.parse_response(it.get("text", "")); r["parse_error"] = err
    if t0_ is None:
        return r
    os.makedirs(f"{ydir}/{tag}", exist_ok=True)
    r["template_raw"] = t0_
    try:
        t, rew = llmsub.normalise_for_emulator(t0_, dp)
    except Exception as e:                      # record and fall back to the unnormalised template
        t, rew = t0_, ["normaliser error: " + type(e).__name__]
    r["template"] = t; r["rewrites"] = rew; r["deploy_params"] = dp
    pth = f"{ydir}/{tag}/{sid}.yaml"
    yaml.safe_dump(t0_, open(pth, "w"), sort_keys=False)
    try:
        r["pack"] = static.evaluate(t, p, dp, use_params=True); r["pack_noparams"] = static.evaluate(t, p, dp, use_params=False)
    except Exception as e:
        r["pack_error"] = repr(e)[:300]
    rec = {"template": t, "deploy_params": dp, "drift_ops": [], "stale": False, "names": {}, "bucket_objects": {}}
    with mock_aws():
        sess = boto3.Session(region_name="us-east-1")
        try:
            dep = live.deploy(rec, "stu", sess); r["deploy"] = dep["status"]
            S = live.snapshot("stu", sess); r["snapshot"] = S
            r["e2e"], r["ev"] = live.probes(S, isolate=False); r["iso"], r["ev_iso"] = live.probes(S, isolate=True)
            r["prov"] = live.provenance(S, p)
        except Exception as e:
            r["deploy"] = "FAILED"; r["deploy_error"] = (type(e).__name__ + ": " + str(e))[:400]; r["tb"] = traceback.format_exc()[-600:]
    r["lint_E"] = cfnlint_errors(pth)
    return r


def finalize(EE):
    for r in EE:
        ok = (r.get("template") is not None) and (r.get("lint_E") == []) and r.get("deploy") == "CREATE_COMPLETE"
        r["real_deployable"] = bool(ok)
        if not ok and r.get("template") is not None and r.get("lint_E"):
            r["deploy_error"] = "CloudFormation validation errors: " + "; ".join(m for _, m in r["lint_E"][:6])
    return EE


def live_score(r):
    return sum(r["iso"].values()) if r.get("real_deployable") else 0


if __name__ == "__main__":
    raw, tag, outp = sys.argv[1], sys.argv[2], sys.argv[3]
    items = [{"model": x["model"], "student": x["student"], "round": x["round"], "text": x.get("text", "")} for x in json.load(open(raw))]
    EE = finalize([eval_one(it, tag) for it in items])
    pickle.dump(EE, open(outp, "wb"))
    print(tag, sum(r["real_deployable"] for r in EE), [live_score(r) for r in EE])
