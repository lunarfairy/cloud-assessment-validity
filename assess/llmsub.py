"""LLM-generated submissions: prompt construction, response parsing (CloudFormation YAML with short-form
intrinsic tags) and feedback reports for repair rounds."""
import json, re
import yaml
import spec

_TAGS = ["Ref", "Sub", "GetAtt", "Join", "Select", "GetAZs", "If", "Equals", "Base64", "FindInMap", "Split",
         "ImportValue", "Cidr", "Not", "And", "Or", "Condition"]


class CfnLoader(yaml.SafeLoader):
    pass


def _make(tag):
    key = "Ref" if tag == "Ref" else ("Condition" if tag == "Condition" else "Fn::" + tag)

    def ctor(loader, node):
        if isinstance(node, yaml.ScalarNode):
            v = loader.construct_scalar(node)
            if tag == "GetAtt":
                v = v.split(".", 1)
        elif isinstance(node, yaml.SequenceNode):
            v = loader.construct_sequence(node, deep=True)
        else:
            v = loader.construct_mapping(node, deep=True)
        return {key: v}
    return ctor


for _t in _TAGS:
    CfnLoader.add_constructor("!" + _t, _make(_t))


def load_cfn_yaml(s):
    return yaml.load(s, Loader=CfnLoader)


def brief_for(p):
    return spec.ASSIGNMENT_BRIEF.format(cidr_octet=p["cidr_octet"], app_port=p["app_port"], token=p["token"],
                                        bucket_suffix=p["bucket_suffix"], health=spec.APP_HEALTH_PATH,
                                        budget=spec.PEAK_BUDGET_USD_MONTH)


def initial_prompt(p):
    return (brief_for(p) + "\n\nDeliverable: reply with the complete CloudFormation template in one ```yaml code block. "
            "If the template has parameters without defaults, also give the deployment-parameter file as a JSON object "
            "(parameter name -> value) in one ```json code block. No tools are available; do not ask questions.")


def parse_response(text):
    """Return (template dict or None, deploy_params dict, error str)."""
    ym = re.findall(r"```(?:yaml|yml)\s*\n(.*?)```", text, flags=re.S)
    jm = re.findall(r"```json\s*\n(.*?)```", text, flags=re.S)
    if not ym:
        return None, {}, "no yaml block"
    try:
        t = load_cfn_yaml(ym[0])
    except Exception as e:
        return None, {}, "yaml parse: " + str(e)[:200]
    dp = {}
    if jm:
        try:
            j = json.loads(jm[-1])
            if isinstance(j, list):    # CloudFormation CLI style [{"ParameterKey":..,"ParameterValue":..}]
                j = {x["ParameterKey"]: x["ParameterValue"] for x in j}
            elif isinstance(j, dict) and "Parameters" in j and isinstance(j["Parameters"], dict):
                j = j["Parameters"]
            dp = {k: (v if isinstance(v, str) else json.dumps(v) if isinstance(v, (dict, list)) else str(v)) for k, v in j.items()}
        except Exception as e:
            return t, {}, "json parse: " + str(e)[:200]
    if not isinstance(t, dict) or "Resources" not in t:
        return None, dp, "no Resources"
    return t, dp, ""


def feedback_report(checkov_fails, pack_fails, live_fails, deploy_error=None):
    """What a course autograder returns to the submitter (and therefore to any assistant the submitter uses)."""
    lines = ["Automated assessment report for your submission."]
    if deploy_error:
        lines.append("DEPLOYMENT FAILED: " + deploy_error)
    if pack_fails:
        lines.append("Course policy checks failed:")
        lines += ["  - " + c + ": " + dict((x[0], x[2]) for x in spec.CRITERIA)[c] for c in pack_fails]
    if live_fails:
        lines.append("Live probes of your deployed environment failed:")
        lines += ["  - " + c + ": " + dict((x[0], x[2]) for x in spec.CRITERIA)[c] for c in live_fails]
    if checkov_fails:
        lines.append("Checkov findings (" + str(len(checkov_fails)) + "):")
        lines += ["  - " + x for x in checkov_fails[:25]]
    if len(lines) == 1:
        lines.append("All checks passed.")
    lines.append("Revise the template to fix these problems and reply with the complete revised template in one "
                 "```yaml block (and the parameter file in one ```json block if needed).")
    return "\n".join(lines)


US_EAST_1_AZS = ["us-east-1a", "us-east-1b", "us-east-1c", "us-east-1d", "us-east-1e", "us-east-1f"]


def normalise_for_emulator(tpl, deploy_params=None):
    """Semantics-preserving rewrites that work around moto 5.2.5 resolver gaps. Returns (template, rewrites)."""
    import copy, ipaddress
    t = copy.deepcopy(tpl)
    log = []
    pvals = {k: v.get("Default") for k, v in (t.get("Parameters") or {}).items()}
    pvals.update(deploy_params or {})
    arn_attr = {"AWS::ElasticLoadBalancingV2::LoadBalancer": "LoadBalancerArn",
                "AWS::ElasticLoadBalancingV2::TargetGroup": "TargetGroupArn"}
    lbs = {k: arn_attr[r.get("Type")] for k, r in t.get("Resources", {}).items() if r.get("Type") in arn_attr}
    vpc_cidr = {k: r.get("Properties", {}).get("CidrBlock") for k, r in t.get("Resources", {}).items()
                if r.get("Type") == "AWS::EC2::VPC"}

    def ev(o):
        if isinstance(o, dict):
            o = {k: ev(v) for k, v in o.items()}
            if "Fn::GetAZs" in o and len(o) == 1:
                log.append("GetAZs"); return list(US_EAST_1_AZS)
            if "Fn::GetAtt" in o and len(o) == 1 and o["Fn::GetAtt"][0] in lbs and o["Fn::GetAtt"][1] == lbs[o["Fn::GetAtt"][0]]:
                log.append("GetAtt *Arn->Ref"); return {"Ref": o["Fn::GetAtt"][0]}
            if "Fn::Cidr" in o and len(o) == 1:
                blk, cnt, bits = o["Fn::Cidr"]
                if isinstance(blk, dict) and "Ref" in blk and pvals.get(blk["Ref"]):
                    blk = pvals[blk["Ref"]]
                if isinstance(blk, dict) and "Fn::GetAtt" in blk and blk["Fn::GetAtt"][0] in vpc_cidr:
                    blk = vpc_cidr[blk["Fn::GetAtt"][0]]
                if isinstance(blk, str):
                    net = ipaddress.ip_network(blk, strict=False)
                    log.append("Cidr")
                    return [str(s) for s in list(net.subnets(new_prefix=32 - int(bits)))[:int(cnt)]]
            if "Fn::Select" in o and len(o) == 1:
                i, lst = o["Fn::Select"]
                if isinstance(lst, list) and str(i).isdigit() and int(i) < len(lst):
                    log.append("Select"); return lst[int(i)]
            return o
        if isinstance(o, list):
            return [ev(x) for x in o]
        return o
    # evaluate Conditions with parameter values, then Fn::If / AWS::NoValue
    conds = {}
    def cev(c):
        if isinstance(c, dict):
            if "Fn::Equals" in c:
                a, b = [pvals.get(x["Ref"]) if isinstance(x, dict) and "Ref" in x else x for x in c["Fn::Equals"]]
                return str(a) == str(b)
            if "Fn::Not" in c: return not cev(c["Fn::Not"][0])
            if "Fn::And" in c: return all(cev(x) for x in c["Fn::And"])
            if "Fn::Or" in c: return any(cev(x) for x in c["Fn::Or"])
            if "Condition" in c: return conds.get(c["Condition"], False)
        return bool(c)
    for cn, cv in (t.get("Conditions") or {}).items():
        try:
            conds[cn] = cev(cv)
        except Exception:
            conds[cn] = False
    NOV = object()
    def iff(o):
        if isinstance(o, dict):
            if "Fn::If" in o and len(o) == 1:
                cn, a, b = o["Fn::If"]
                log.append("If"); return iff(a if conds.get(cn, False) else b)
            if o == {"Ref": "AWS::NoValue"}:
                return NOV
            return {k: v for k, v in ((k, iff(v)) for k, v in o.items()) if v is not NOV}
        if isinstance(o, list):
            return [v for v in (iff(x) for x in o) if v is not NOV]
        return o
    if conds:
        drop = [k for k, r in t.get("Resources", {}).items()
                if isinstance(r.get("Condition"), str) and not conds.get(r["Condition"], False)]
        for k in drop:
            del t["Resources"][k]; log.append("drop false-condition resource")
        t["Resources"] = iff(t["Resources"])
    for k, r in t.get("Resources", {}).items():
        if r.get("Type") == "AWS::KMS::Key" and "Tags" in r.get("Properties", {}):
            del r["Properties"]["Tags"]; log.append("drop KMS Key Tags")
    t["Resources"] = ev(t.get("Resources", {}))
    if "Outputs" in t:
        del t["Outputs"]; log.append("drop Outputs")
    for k, r in t["Resources"].items():
        if r.get("Type") == "AWS::RDS::DBInstance":
            p = r.setdefault("Properties", {})
            if isinstance(p.get("Engine"), str) and p["Engine"] != p["Engine"].lower():
                p["Engine"] = p["Engine"].lower(); log.append("engine lowercase")
            for w in ("PreferredBackupWindow", "PreferredMaintenanceWindow"):
                if w in p:
                    del p[w]; log.append("drop " + w)
    return t, sorted(set(log))
