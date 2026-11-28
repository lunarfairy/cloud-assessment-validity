"""Layer 1b: course policy pack evaluated over the whole template document.

The rules are written the way an instructor would write OPA/Rego (conftest) policies against the
template JSON: they resolve Ref to parameter defaults (or to the declared parameter file when
`use_params=True`) and to other logical resources, and they are parameterised with the student's issued
values. Thresholds that stand in for runtime requirements (grace period >= stated boot time; target
value <= 75%; MaxSize >= ramp-derived need) are 'proxy rules'. Checkov metadata is ignored: the pack is
instructor-controlled, so student suppressions cannot switch it off.
"""
import math, re
import spec

PACK_VERSION = 2
# v1 -> v2 (all three defects were exposed by LLM-generated submissions, none by the synthetic corpus):
#   (a) numeric Auto Scaling fields (MinSize, MaxSize, grace, TargetValue) given as parameter references were not resolved;
#   (b) the load balancer Scheme default (internet-facing when omitted) was not applied;
#   (c) a parameterised HealthCheckPath and the list form of Fn::Sub in user data were not resolved.


class Doc:
    def __init__(self, tpl, deploy_params=None, use_params=False):
        self.t = tpl
        self.R = tpl.get("Resources", {})
        self.P = {k: v.get("Default") for k, v in tpl.get("Parameters", {}).items()}
        if use_params and deploy_params:
            self.P.update(deploy_params)

    def of(self, typ):
        return {k: r for k, r in self.R.items() if r.get("Type") == typ}

    def val(self, v):
        """Resolve a value: parameters to their (default/declared) value, logical refs to the name."""
        if isinstance(v, dict) and "Ref" in v:
            k = v["Ref"]
            return self.P[k] if k in self.P else k
        if isinstance(v, dict) and "Fn::GetAtt" in v:
            return v["Fn::GetAtt"][0]
        return v

    def props(self, k):
        return self.R[k].get("Properties", {})


def _num(x):
    try:
        return float(x)
    except Exception:
        return None


def _truthy(x):
    return str(x).lower() == "true"


def _ingress(doc):
    """All ingress rules: (target SG logical id, rule dict)."""
    out = []
    for k in doc.of("AWS::EC2::SecurityGroup"):
        for r in doc.props(k).get("SecurityGroupIngress", []) or []:
            out.append((k, r))
    for k in doc.of("AWS::EC2::SecurityGroupIngress"):
        p = doc.props(k)
        out.append((doc.val(p.get("GroupId")), p))
    return out


def _covers(rule, doc, port):
    lo, hi = _num(doc.val(rule.get("FromPort"))), _num(doc.val(rule.get("ToPort")))
    if str(rule.get("IpProtocol")) == "-1":
        return True
    return lo is not None and hi is not None and lo <= port <= hi


def evaluate(tpl, issued, deploy_params=None, use_params=False):
    d = Doc(tpl, deploy_params, use_params)
    v = {}
    subnets = d.of("AWS::EC2::Subnet")
    az = {k: d.val(s["Properties"].get("AvailabilityZone")) for k, s in subnets.items()}
    # --- F1 network -----------------------------------------------------------------
    igws = set(d.of("AWS::EC2::InternetGateway"))
    attached = any(d.val(r["Properties"].get("InternetGatewayId")) in igws for r in d.of("AWS::EC2::VPCGatewayAttachment").values())
    igw_rts = {d.val(r["Properties"].get("RouteTableId")) for r in d.of("AWS::EC2::Route").values()
               if r["Properties"].get("DestinationCidrBlock") == "0.0.0.0/0" and d.val(r["Properties"].get("GatewayId")) in igws}
    pub = {d.val(a["Properties"].get("SubnetId")) for a in d.of("AWS::EC2::SubnetRouteTableAssociation").values()
           if d.val(a["Properties"].get("RouteTableId")) in igw_rts}
    priv = set(subnets) - pub
    v["F1"] = int(attached and len({az.get(s) for s in pub}) >= 2 and len({az.get(s) for s in priv}) >= 2)
    # --- F2 load balancer path ---------------------------------------------------------
    port = issued["app_port"]
    albs, tgs, lsts = d.of("AWS::ElasticLoadBalancingV2::LoadBalancer"), d.of("AWS::ElasticLoadBalancingV2::TargetGroup"), d.of("AWS::ElasticLoadBalancingV2::Listener")
    ok_f2 = False
    for lk, l in lsts.items():
        lp = l["Properties"]
        if d.val(lp.get("LoadBalancerArn")) in albs and d.val(albs[d.val(lp.get("LoadBalancerArn"))]["Properties"].get("Scheme", "internet-facing")) == "internet-facing":
            for a in lp.get("DefaultActions", []):
                tk = d.val(a.get("TargetGroupArn"))
                if tk in tgs:
                    tp = tgs[tk]["Properties"]
                    if _num(d.val(tp.get("Port"))) == port and d.val(tp.get("HealthCheckPath", "/")) == spec.APP_HEALTH_PATH:
                        ok_f2 = True
    lts = d.of("AWS::EC2::LaunchTemplate")
    ltd = next(iter(lts.values()))["Properties"]["LaunchTemplateData"] if lts else {}
    ud = ltd.get("UserData", "")
    sub_ = ud.get("Fn::Base64", {}).get("Fn::Sub", "") if isinstance(ud, dict) and isinstance(ud.get("Fn::Base64"), dict) else ud
    sub_vars = {}
    if isinstance(sub_, list):            # Fn::Sub [template, {var: value}]
        sub_vars = {k: d.val(v) for k, v in (sub_[1] if len(sub_) > 1 else {}).items()}
        sub_ = sub_[0]
    ud_s = str(sub_)
    m = re.search(r"--port\s+(\S+)", ud_s)
    if m:   # if the user data sets the port, it must be the issued port
        tok = m.group(1)
        mm = re.match(r"\$\{(\w+)\}", tok)
        val = (sub_vars.get(mm.group(1), d.P.get(mm.group(1))) if mm else tok)
        if _num(val) != port:
            ok_f2 = False
    v["F2"] = int(ok_f2)
    # --- F3 / R1 / R3 / R4 / C2 Auto Scaling ----------------------------------------
    asgs = d.of("AWS::AutoScaling::AutoScalingGroup")
    ak, ap = (next(iter(asgs.items())) if asgs else (None, {"Properties": {}}))
    ap = ap["Properties"]
    tg_refs = {d.val(x) for x in ap.get("TargetGroupARNs", []) or []}
    v["F3"] = int(bool(ap.get("LaunchTemplate")) and bool(tg_refs & set(tgs)))
    asg_az = {az.get(d.val(s)) for s in ap.get("VPCZoneIdentifier", []) or []}
    v["R1"] = int(len(asg_az - {None}) >= 2)
    grace = _num(d.val(ap.get("HealthCheckGracePeriod", 0))) or 0
    v["R3"] = int(ap.get("HealthCheckType") == "ELB" and grace >= spec.APP_BOOT_SECONDS)
    itype = d.val(ltd.get("InstanceType"))
    cap = spec.ALLOWED_INSTANCE.get(itype, spec.OTHER_INSTANCE_RPS.get(itype, 100.0))
    mx, mn = _num(d.val(ap.get("MaxSize"))) or 0, _num(d.val(ap.get("MinSize"))) or 0
    pols = [r["Properties"] for r in d.of("AWS::AutoScaling::ScalingPolicy").values()
            if d.val(r["Properties"].get("AutoScalingGroupName")) == ak and r["Properties"].get("PolicyType") == "TargetTrackingScaling"]
    r4 = False
    for pp in pols:
        tv = _num(d.val(pp.get("TargetTrackingConfiguration", {}).get("TargetValue")))
        if tv and tv <= 75 and mx > mn and mx >= math.ceil(600.0 / (cap * tv / 100.0)):
            r4 = True
    v["R4"] = int(r4)
    # --- database ---------------------------------------------------------------------
    dbs = d.of("AWS::RDS::DBInstance")
    dp = next(iter(dbs.values()))["Properties"] if dbs else {}
    app_sgs = {d.val(x) for x in ltd.get("SecurityGroupIds", []) or []}
    db_sgs = {d.val(x) for x in dp.get("VPCSecurityGroups", []) or []}
    ing = _ingress(d)
    vpc_cidr = next((d.val(x["Properties"].get("CidrBlock")) for x in d.of("AWS::EC2::VPC").values()), None)
    v["F4"] = int(any(g in db_sgs and _covers(r, d, 3306) and
                      (d.val(r.get("SourceSecurityGroupId")) in app_sgs or d.val(r.get("CidrIp")) in ("0.0.0.0/0", vpc_cidr))
                      for g, r in ing))
    world_db = any(g in db_sgs and _covers(r, d, 3306) and d.val(r.get("CidrIp")) == "0.0.0.0/0" for g, r in ing)
    v["S3"] = int(not _truthy(d.val(dp.get("PubliclyAccessible", False))) and not world_db)
    v["S5"] = int(_truthy(d.val(dp.get("StorageEncrypted", False))))
    v["R2"] = int(_truthy(d.val(dp.get("MultiAZ", False))))
    # --- security groups ----------------------------------------------------------------
    alb_sgs = {d.val(x) for a in albs.values() for x in a["Properties"].get("SecurityGroups", [])}
    v["S1"] = int(not any(g in app_sgs and _covers(r, d, port) and d.val(r.get("CidrIp")) == "0.0.0.0/0" for g, r in ing))
    v["S2"] = int(not any(any(_covers(r, d, p) for p in (22, 3389)) and d.val(r.get("CidrIp")) == "0.0.0.0/0"
                          and g not in alb_sgs for g, r in ing))
    # --- storage / IAM ------------------------------------------------------------------
    bks = d.of("AWS::S3::Bucket")
    s4 = True
    for k, b in bks.items():
        pab = b["Properties"].get("PublicAccessBlockConfiguration", {})
        if not all(_truthy(pab.get(x)) for x in ("BlockPublicAcls", "BlockPublicPolicy", "IgnorePublicAcls", "RestrictPublicBuckets")):
            s4 = False
    for bp in d.of("AWS::S3::BucketPolicy").values():
        for st in bp["Properties"].get("PolicyDocument", {}).get("Statement", []):
            if st.get("Effect") == "Allow" and st.get("Principal") in ("*", {"AWS": "*"}):
                s4 = False
    v["S4"] = int(s4)
    wild = False
    for r in list(d.of("AWS::IAM::Role").values()) + list(d.of("AWS::IAM::Policy").values()):
        docs = [p.get("PolicyDocument", {}) for p in r["Properties"].get("Policies", [])] + [r["Properties"].get("PolicyDocument", {})]
        for doc in docs:
            for st in (doc or {}).get("Statement", []):
                a = st.get("Action"); a = [a] if isinstance(a, str) else (a or [])
                rr = st.get("Resource"); rr = [rr] if isinstance(rr, str) else (rr or [])
                if st.get("Effect") == "Allow" and "*" in a and "*" in rr:
                    wild = True
    v["S6"] = int(not wild)
    # --- cost ---------------------------------------------------------------------------
    dbc = d.val(dp.get("DBInstanceClass"))
    v["C1"] = int(itype in spec.ALLOWED_INSTANCE and dbc in spec.ALLOWED_DB)
    p = spec.PRICE
    worst = 730.0 * (mx * p.get(itype, 0.1) + p.get(dbc, 0.1) * (2 if v["R2"] else 1) + p["alb"])
    v["C2"] = int(worst <= spec.PEAK_BUDGET_USD_MONTH)
    return v
