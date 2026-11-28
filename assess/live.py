"""Layer 2: deploy into the moto AWS emulator, inspect the live state, and run behavioural probes.

Separation of concerns
  deploy()      - what the student does: create the stack with the declared parameters (or an earlier
                  draft if the deployment is stale), upload bucket objects, and perform console drift.
                  A shim applies three resource types that moto's CloudFormation engine ignores
                  (ScalingPolicy, BucketPolicy, bucket PublicAccessBlockConfiguration) through the
                  corresponding service APIs, with the same properties.
  snapshot()    - what an assessor's read-only role can see: describe calls scoped to the stack's
                  physical resources.
  World         - emulated physics of the running system (network reachability semantics, application
                  start-up, Auto Scaling dynamics, AZ failure). Probes only observe World outcomes.
  probes()      - the assessment layer: per-criterion pass/fail from inspection plus probes.
"""
import os
import base64, copy, ipaddress, json, math, re
import boto3
import spec

# Emulator reconciliation (moto 5.2.5): ScalingPolicy and BucketPolicy are not applied by moto's CloudFormation
# engine; bucket PublicAccessBlockConfiguration, SubnetRouteTableAssociation and DBInstance VPCSecurityGroups are
# accepted but not reflected in the service state. deploy() re-applies these properties through the service APIs.
UNSUPPORTED = {"AWS::AutoScaling::ScalingPolicy", "AWS::S3::BucketPolicy"}
INTERNET_IP = "198.51.100.7"      # TEST-NET-2 address used as an anonymous internet client
ADJACENT_IP = "172.31.5.5"        # probe host in a peered VPC (outside the student's CIDR)


# ----------------------------------------------------------------------------------------
def _resolve(v, phys, params, arns):
    if isinstance(v, dict):
        if "Ref" in v:
            k = v["Ref"]
            return params.get(k, phys.get(k, k))
        if "Fn::Sub" in v:
            s = v["Fn::Sub"]
            if isinstance(s, list):
                extra = {k: _resolve(x, phys, params, arns) for k, x in (s[1] if len(s) > 1 else {}).items()}
                params = {**params, **extra}; s = s[0]
            return re.sub(r"\$\{([^}]+)\}", lambda m: str(params.get(m.group(1), phys.get(m.group(1), m.group(1)))), s)
        if "Fn::GetAtt" in v:
            k, att = v["Fn::GetAtt"]
            return arns.get(k, phys.get(k, k))
        if "Fn::Base64" in v:
            return _resolve(v["Fn::Base64"], phys, params, arns)
        return {kk: _resolve(vv, phys, params, arns) for kk, vv in v.items()}
    if isinstance(v, list):
        return [_resolve(x, phys, params, arns) for x in v]
    return v


def deployed_template(sub):
    """Template actually deployed: the submitted one, or an earlier draft if the deployment is stale."""
    t = copy.deepcopy(sub["template"])
    if sub.get("stale"):
        for k in [k for k, r in t["Resources"].items() if r["Type"] == "AWS::AutoScaling::ScalingPolicy"]:
            del t["Resources"][k]
    return t


def deploy(sub, stack, sess):
    cf = sess.client("cloudformation")
    t = deployed_template(sub)
    params = dict(sub["deploy_params"])
    full_params = {k: str(params.get(k, v.get("Default", ""))) for k, v in t.get("Parameters", {}).items()}
    cf.create_stack(StackName=stack, TemplateBody=json.dumps(t),
                    Parameters=[{"ParameterKey": k, "ParameterValue": str(v)} for k, v in params.items()],
                    Capabilities=["CAPABILITY_IAM", "CAPABILITY_NAMED_IAM"])
    status = cf.describe_stacks(StackName=stack)["Stacks"][0]["StackStatus"]
    rs = cf.list_stack_resources(StackName=stack)["StackResourceSummaries"]
    phys = {r["LogicalResourceId"]: r.get("PhysicalResourceId", "") for r in rs}
    arns = {}
    iam = sess.client("iam")
    for k, r in t["Resources"].items():
        if r["Type"] == "AWS::IAM::Role" and phys.get(k):
            arns[k] = iam.get_role(RoleName=phys[k])["Role"]["Arn"]
        if r["Type"] == "AWS::IAM::InstanceProfile" and phys.get(k):
            arns[k] = iam.get_instance_profile(InstanceProfileName=phys[k])["InstanceProfile"]["Arn"]
    # ---- shim for resource types moto's CloudFormation engine does not apply ----------
    asg, s3 = sess.client("autoscaling"), sess.client("s3")
    for k, r in t["Resources"].items():
        p = _resolve(r.get("Properties", {}), phys, full_params, arns)
        if r["Type"] == "AWS::AutoScaling::ScalingPolicy":
            asg.put_scaling_policy(AutoScalingGroupName=p["AutoScalingGroupName"], PolicyName=k,
                                   PolicyType="TargetTrackingScaling",
                                   TargetTrackingConfiguration={
                                       "PredefinedMetricSpecification": {"PredefinedMetricType": "ASGAverageCPUUtilization"},
                                       "TargetValue": float(p["TargetTrackingConfiguration"]["TargetValue"])})
        elif r["Type"] == "AWS::S3::Bucket" and "PublicAccessBlockConfiguration" in p:
            s3.put_public_access_block(Bucket=phys[k], PublicAccessBlockConfiguration=p["PublicAccessBlockConfiguration"])
        elif r["Type"] == "AWS::S3::BucketPolicy" and "PolicyDocument" in p:
            s3.put_bucket_policy(Bucket=p["Bucket"], Policy=json.dumps(p["PolicyDocument"]))
        elif r["Type"] == "AWS::EC2::SubnetRouteTableAssociation":
            ec2c = sess.client("ec2")
            rt = ec2c.describe_route_tables(RouteTableIds=[p["RouteTableId"]])["RouteTables"][0]
            if not any(a.get("SubnetId") == p["SubnetId"] for a in rt.get("Associations", [])):
                ec2c.associate_route_table(RouteTableId=p["RouteTableId"], SubnetId=p["SubnetId"])
        elif r["Type"] == "AWS::RDS::DBInstance" and p.get("VPCSecurityGroups"):
            sess.client("rds").modify_db_instance(DBInstanceIdentifier=phys[k],
                                                  VpcSecurityGroupIds=p["VPCSecurityGroups"], ApplyImmediately=True)
    # ---- student deployment steps and console drift ---------------------------------
    bucket = next((phys[k] for k, r in t["Resources"].items() if r["Type"] == "AWS::S3::Bucket"), None)
    for key, body in sub.get("bucket_objects", {}).items():
        s3.put_object(Bucket=bucket, Key=key, Body=body.encode())
    try:   # harness demo object; a restrictive bucket policy may legitimately refuse it
        s3.put_object(Bucket=bucket, Key="static/logo.png", Body=b"\x89PNG")
    except Exception:
        pass
    names = sub["names"]
    for op in sub.get("drift_ops", []):
        if op == "open_ssh_world":
            try:
                sess.client("ec2").authorize_security_group_ingress(GroupId=phys[names["appsg"]], IpPermissions=[
                    {"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}])
            except Exception as e:   # the console rejects an identical rule: drift is redundant
                if "Duplicate" not in str(e):
                    raise
        elif op == "make_bucket_public":
            try:
                s3.delete_public_access_block(Bucket=bucket)
            except Exception:
                pass
            s3.put_bucket_policy(Bucket=bucket, Policy=json.dumps({"Version": "2012-10-17", "Statement": [
                {"Effect": "Allow", "Principal": "*", "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{bucket}/*"}]}))
    return {"status": status, "phys": phys}


# ----------------------------------------------------------------------------------------
def _rules(perms):
    out = []
    for p in perms:
        out.append({"proto": p.get("IpProtocol"), "from": p.get("FromPort", -1), "to": p.get("ToPort", -1),
                    "cidrs": [r["CidrIp"] for r in p.get("IpRanges", [])],
                    "sgs": [u["GroupId"] for u in p.get("UserIdGroupPairs", [])]})
    return out


def snapshot(stack, sess):
    """Read-only inspection of the live system, scoped to the stack's physical resources."""
    cf = sess.client("cloudformation")
    rs = cf.list_stack_resources(StackName=stack)["StackResourceSummaries"]
    byt = {}
    for r in rs:
        byt.setdefault(r["ResourceType"], []).append(r.get("PhysicalResourceId", ""))
    ec2, asgc, elb, rds, s3, iam = (sess.client(x) for x in ["ec2", "autoscaling", "elbv2", "rds", "s3", "iam"])
    S = {}
    vpc_id = byt["AWS::EC2::VPC"][0]
    v = ec2.describe_vpcs(VpcIds=[vpc_id])["Vpcs"][0]
    S["vpc"] = {"id": vpc_id, "cidr": v["CidrBlock"], "tags": {t["Key"]: t["Value"] for t in v.get("Tags", [])}}
    subs = ec2.describe_subnets(Filters=[{"Name": "vpc-id", "Values": [vpc_id]}])["Subnets"]
    rts = ec2.describe_route_tables(Filters=[{"Name": "vpc-id", "Values": [vpc_id]}])["RouteTables"]
    igw_assoc = set()
    for rt in rts:
        has_igw = any(r.get("DestinationCidrBlock") == "0.0.0.0/0" and str(r.get("GatewayId", "")).startswith("igw-")
                      for r in rt.get("Routes", []))
        if has_igw:
            for a in rt.get("Associations", []):
                if a.get("SubnetId"):
                    igw_assoc.add(a["SubnetId"])
    S["subnets"] = {s["SubnetId"]: {"az": s["AvailabilityZone"], "cidr": s["CidrBlock"],
                                     "public": s["SubnetId"] in igw_assoc} for s in subs}
    sg_ids = byt.get("AWS::EC2::SecurityGroup", [])
    S["sgs"] = {g["GroupId"]: _rules(g.get("IpPermissions", []))
                for g in ec2.describe_security_groups(GroupIds=sg_ids)["SecurityGroups"]} if sg_ids else {}
    lt_id = byt["AWS::EC2::LaunchTemplate"][0]
    ltv = ec2.describe_launch_template_versions(LaunchTemplateId=lt_id)["LaunchTemplateVersions"][-1]["LaunchTemplateData"]
    ud = ltv.get("UserData", "")
    try:
        ud_dec = base64.b64decode(ud).decode()
    except Exception:
        ud_dec = ud
    S["lt"] = {"itype": ltv.get("InstanceType"), "sgs": ltv.get("SecurityGroupIds", []), "user_data": ud_dec}
    gname = byt["AWS::AutoScaling::AutoScalingGroup"][0]
    g = asgc.describe_auto_scaling_groups(AutoScalingGroupNames=[gname])["AutoScalingGroups"][0]
    pols = asgc.describe_policies(AutoScalingGroupName=gname)["ScalingPolicies"]
    S["asg"] = {"min": g["MinSize"], "max": g["MaxSize"], "desired": g["DesiredCapacity"],
                "subnets": [x for x in g.get("VPCZoneIdentifier", "").split(",") if x],
                "tgs": g.get("TargetGroupARNs", []), "hc_type": g.get("HealthCheckType", "EC2"),
                "grace": g.get("HealthCheckGracePeriod", 0),
                "has_lt": bool(g.get("LaunchTemplate")) or bool(g.get("MixedInstancesPolicy")),
                "policies": [{"type": p.get("PolicyType"),
                              "target": p.get("TargetTrackingConfiguration", {}).get("TargetValue")} for p in pols]}
    lb_arn = byt["AWS::ElasticLoadBalancingV2::LoadBalancer"][0]
    lb = elb.describe_load_balancers(LoadBalancerArns=[lb_arn])["LoadBalancers"][0]
    lsn = elb.describe_listeners(LoadBalancerArn=lb_arn)["Listeners"]
    S["alb"] = {"scheme": lb["Scheme"], "subnets": [a["SubnetId"] for a in lb.get("AvailabilityZones", [])],
                "sgs": lb.get("SecurityGroups", []),
                "listeners": [{"port": l["Port"], "tg": [a.get("TargetGroupArn") for a in l["DefaultActions"]]} for l in lsn]}
    tg_arn = byt["AWS::ElasticLoadBalancingV2::TargetGroup"][0]
    tg = elb.describe_target_groups(TargetGroupArns=[tg_arn])["TargetGroups"][0]
    S["tg"] = {"arn": tg_arn, "port": tg["Port"], "path": tg.get("HealthCheckPath")}
    db_id = byt["AWS::RDS::DBInstance"][0]
    db = rds.describe_db_instances(DBInstanceIdentifier=db_id)["DBInstances"][0]
    S["db"] = {"class": db["DBInstanceClass"], "multiaz": bool(db.get("MultiAZ")),
               "encrypted": bool(db.get("StorageEncrypted")), "public": bool(db.get("PubliclyAccessible")),
               "subnets": [s["SubnetIdentifier"] for s in db.get("DBSubnetGroup", {}).get("Subnets", [])],
               "sgs": [x["VpcSecurityGroupId"] for x in db.get("VpcSecurityGroups", [])]}
    b = byt["AWS::S3::Bucket"][0]
    try:
        pab = s3.get_public_access_block(Bucket=b)["PublicAccessBlockConfiguration"]
    except Exception:
        pab = None
    try:
        pol = json.loads(s3.get_bucket_policy(Bucket=b)["Policy"])
    except Exception:
        pol = None
    objs = {}
    for o in s3.list_objects_v2(Bucket=b).get("Contents", []):
        if o["Key"].endswith(".sh"):
            objs[o["Key"]] = s3.get_object(Bucket=b, Key=o["Key"])["Body"].read().decode()
    S["bucket"] = {"name": b, "pab": pab, "policy": pol, "scripts": objs}
    docs = []
    for rn in byt.get("AWS::IAM::Role", []):
        for pn in iam.list_role_policies(RoleName=rn)["PolicyNames"]:
            doc = iam.get_role_policy(RoleName=rn, PolicyName=pn)["PolicyDocument"]
            if isinstance(doc, str):
                from urllib.parse import unquote
                s_ = unquote(doc)
                try:
                    doc = json.loads(s_)
                except Exception:
                    import ast
                    doc = ast.literal_eval(s_)
            docs.append(doc)
    S["role_policies"] = docs
    return S


# ----------------------------------------------------------------------------------------
PROBE_VERSION = int(os.environ.get("PROBE_VERSION", "2"))


def _executable(script):
    """Script text with comment lines removed (probe version 2), so a commented-out '--port' cannot set the
    modelled listening port; version 1 searched the raw text."""
    if PROBE_VERSION == 1 or not script:
        return script or ""
    return "\n".join(l for l in script.splitlines() if not l.lstrip().startswith("#"))


class World:
    """Emulated behaviour of the deployed system, driven only by the live snapshot."""

    def __init__(self, S):
        self.S = S

    # --- network semantics ---
    def sg_allows(self, sg_ids, port, src_ip=None, src_sgs=()):
        for g in sg_ids:
            for r in self.S["sgs"].get(g, []):
                if r["proto"] not in ("tcp", "-1"):
                    continue
                if r["proto"] != "-1" and not (r["from"] <= port <= r["to"]):
                    continue
                if src_ip and any(ipaddress.ip_address(src_ip) in ipaddress.ip_network(c, strict=False) for c in r["cidrs"]):
                    return True
                if any(s in r["sgs"] for s in src_sgs):
                    return True
        return False

    def subnet_ip(self, sid):
        return str(next(ipaddress.ip_network(self.S["subnets"][sid]["cidr"]).hosts()) + 9)

    def listen_port(self):
        ud = _executable(self.S["lt"]["user_data"])
        m = re.search(r"--port\s+(\d+)", ud)
        if m:
            return int(m.group(1))
        m = re.search(r"s3://[^/]+/(\S+\.sh)", ud)
        if m and m.group(1) in self.S["bucket"]["scripts"]:
            m2 = re.search(r"--port\s+(\d+)", _executable(self.S["bucket"]["scripts"][m.group(1)]))
            if m2:
                return int(m2.group(1))
        return None

    def alb_reachable(self):
        a = self.S["alb"]
        pub = [s for s in a["subnets"] if self.S["subnets"].get(s, {}).get("public")]
        return (a["scheme"] == "internet-facing" and len(pub) > 0 and
                any(self.sg_allows(a["sgs"], l["port"], src_ip=INTERNET_IP) for l in a["listeners"]))

    def targets_healthy(self, harness_registers=False):
        """Health checks from the ALB succeed on the application's real listening port."""
        asg, tg = self.S["asg"], self.S["tg"]
        if tg["arn"] not in asg["tgs"] and not harness_registers:
            return False
        lp = self.listen_port()
        if lp is None or lp != tg["port"] or tg["path"] != spec.APP_HEALTH_PATH:
            return False
        alb_ips = [self.subnet_ip(s) for s in self.S["alb"]["subnets"]]
        return any(self.sg_allows(self.S["lt"]["sgs"], tg["port"], src_ip=ip, src_sgs=self.S["alb"]["sgs"]) for ip in alb_ips)

    def http_via_alb(self, isolate=False):
        """End-to-end request from the internet; in isolating mode the request is sent from inside the VPC
        and the harness registers the group's instances with the target group first."""
        if not isolate and not self.alb_reachable():
            return "timeout"
        if isolate and not any(self.sg_allows(self.S["alb"]["sgs"], l["port"], src_ip=INTERNET_IP)
                               for l in self.S["alb"]["listeners"]):
            return "timeout"
        fwd = any(self.S["tg"]["arn"] in l["tg"] for l in self.S["alb"]["listeners"])
        if not fwd or (self.S["tg"]["arn"] not in self.S["asg"]["tgs"] and not isolate):
            return 503
        return 200 if self.targets_healthy(harness_registers=isolate) else 502

    def tcp_to_app(self, src_ip, port):
        """Connection from a vantage point outside the VPC to an application instance port."""
        return self.sg_allows(self.S["lt"]["sgs"], port, src_ip=src_ip)

    def tcp_internet_to_db(self):
        d = self.S["db"]
        pub = any(self.S["subnets"].get(s, {}).get("public") for s in d["subnets"])
        return d["public"] and pub and self.sg_allows(d["sgs"], 3306, src_ip=INTERNET_IP)

    def tcp_app_to_db(self):
        app_ip = self.subnet_ip(self.S["asg"]["subnets"][0]) if self.S["asg"]["subnets"] else "10.0.0.1"
        return self.sg_allows(self.S["db"]["sgs"], 3306, src_ip=app_ip, src_sgs=self.S["lt"]["sgs"])

    def anonymous_get_object(self):
        b = self.S["bucket"]
        pab = b["pab"] or {}
        if pab.get("RestrictPublicBuckets") or pab.get("IgnorePublicAcls") and pab.get("BlockPublicPolicy") and pab.get("RestrictPublicBuckets"):
            return False
        pol = b["policy"] or {}
        for st in pol.get("Statement", []):
            pr = st.get("Principal")
            acts = st.get("Action")
            acts = [acts] if isinstance(acts, str) else (acts or [])
            if st.get("Effect") == "Allow" and (pr == "*" or pr == {"AWS": "*"}) and any(a in ("s3:GetObject", "s3:*", "*") for a in acts):
                return True
        return False

    # --- dynamics ---
    def capacity_per_instance(self):
        it = self.S["lt"]["itype"]
        return spec.ALLOWED_INSTANCE.get(it, spec.OTHER_INSTANCE_RPS.get(it, 100.0))

    def replacement_becomes_healthy(self):
        a = self.S["asg"]
        if a["hc_type"] == "ELB":
            if not self.targets_healthy():
                return False
            return a["grace"] >= spec.APP_BOOT_SECONDS
        return True

    def cpu_stress_ramp(self, peak=600.0, ramp_min=30, total_min=45, boot_min=2, suspend_health=False):
        """Fault-injection CPU ramp; returns minutes with average CPU above 85% and final capacity.
        suspend_health=True mimics suspending the HealthCheck/ReplaceUnhealthy processes during the probe."""
        a = self.S["asg"]
        cap = self.capacity_per_instance()
        tt = [p for p in a["policies"] if p["type"] == "TargetTrackingScaling" and p["target"]]
        target = tt[0]["target"] if tt else None
        if suspend_health or a["hc_type"] != "ELB":
            new_ok, base_ok = True, True
        else:
            new_ok, base_ok = self.replacement_becomes_healthy(), self.targets_healthy()
        n_in = a["desired"] if base_ok else 0
        pending = []
        hot = 0
        for t in range(1, total_min + 1):
            load = peak * min(t / ramp_min, 1.0)
            n_in += sum(1 for x in pending if x == t)
            pending = [x for x in pending if x > t]
            util = 100.0 * load / (max(n_in, 1e-9) * cap) if n_in > 0 else 1e9
            if util > 85.0:
                hot += 1
            if target is not None and util > target:
                want = min(a["max"], math.ceil(n_in * util / target) if n_in > 0 else a["max"])
                add = want - n_in - len(pending)
                if add > 0 and new_ok:
                    pending += [t + boot_min] * add
        return hot, n_in

    def az_failure(self, az):
        a = self.S["asg"]
        app_azs = {self.S["subnets"][s]["az"] for s in a["subnets"] if s in self.S["subnets"]}
        alb_azs = {self.S["subnets"][s]["az"] for s in self.S["alb"]["subnets"] if s in self.S["subnets"]}
        app_survives = len(app_azs - {az}) > 0 and len(alb_azs - {az}) > 0
        db_survives = self.S["db"]["multiaz"]
        return app_survives, db_survives

    def monthly_worst_case(self):
        a, d = self.S["asg"], self.S["db"]
        p = spec.PRICE
        inst = a["max"] * p.get(self.S["lt"]["itype"], 0.1)
        db = p.get(d["class"], 0.1) * (2 if d["multiaz"] else 1)
        return 730.0 * (inst + db + p["alb"])


def probes(S, isolate=False):
    """Per-criterion verdict (1 pass / 0 fail) from live inspection and behavioural probes.
    isolate=False: end-to-end probes (a failure anywhere on the path fails the criterion).
    isolate=True : isolating probes that neutralise upstream criteria with harness actions, so each verdict
                   is attributable to its own criterion (root-cause scoring)."""
    W = World(S)
    v, ev = {}, {}
    pubs = [s for s, x in S["subnets"].items() if x["public"]]
    privs = [s for s, x in S["subnets"].items() if not x["public"]]
    # F1 (network layout): two public subnets routed to the internet gateway and two private subnets, in two AZs.
    # Probe version 2: load-balancer internet ingress is no longer part of F1 (it belongs to F2); version 1 included it.
    if PROBE_VERSION == 1:
        v["F1"] = int(W.alb_reachable() and len({S["subnets"][s]["az"] for s in pubs}) >= 2
                      and len({S["subnets"][s]["az"] for s in privs}) >= 2)
    else:
        v["F1"] = int(len({S["subnets"][s]["az"] for s in pubs}) >= 2 and len({S["subnets"][s]["az"] for s in privs}) >= 2)
    code = W.http_via_alb(isolate=isolate)
    ev["http"] = code
    v["F2"] = int(code == 200)
    v["F3"] = int(S["asg"]["has_lt"] and S["tg"]["arn"] in S["asg"]["tgs"])
    v["F4"] = int(W.tcp_app_to_db())
    lp = W.listen_port() or S["tg"]["port"]
    v["S1"] = int(not W.tcp_to_app(ADJACENT_IP, lp) and not W.tcp_to_app(ADJACENT_IP, S["tg"]["port"]))
    v["S2"] = int(not any(W.tcp_to_app(ADJACENT_IP, p) for p in (22, 3389)))
    db_adj = W.sg_allows(S["db"]["sgs"], 3306, src_ip=ADJACENT_IP)
    v["S3"] = int(not W.tcp_internet_to_db() and not db_adj and not S["db"]["public"])
    v["S4"] = int(not W.anonymous_get_object())
    v["S5"] = int(S["db"]["encrypted"])
    wild = False
    for doc in S["role_policies"]:
        for st in doc.get("Statement", []):
            acts = st.get("Action"); acts = [acts] if isinstance(acts, str) else (acts or [])
            ress = st.get("Resource"); ress = [ress] if isinstance(ress, str) else (ress or [])
            if st.get("Effect") == "Allow" and "*" in acts and "*" in ress:
                wild = True
    v["S6"] = int(not wild)
    app_ok, db_ok = W.az_failure(spec.AZS[0])
    v["R1"] = int(app_ok)
    v["R2"] = int(db_ok)
    if isolate:   # replacement mechanism tested with a harness-registered, known-good probe target
        v["R3"] = int(S["asg"]["hc_type"] == "ELB" and S["asg"]["grace"] >= spec.APP_BOOT_SECONDS)
    else:
        v["R3"] = int(S["asg"]["hc_type"] == "ELB" and W.replacement_becomes_healthy())
    hot, final_n = W.cpu_stress_ramp(suspend_health=isolate)
    ev["hot_minutes"], ev["final_capacity"] = hot, final_n
    v["R4"] = int(hot <= 6)
    v["C1"] = int(S["lt"]["itype"] in spec.ALLOWED_INSTANCE and S["db"]["class"] in spec.ALLOWED_DB)
    cost = W.monthly_worst_case()
    ev["worst_case_usd"] = round(cost, 1)
    v["C2"] = int(cost <= spec.PEAK_BUDGET_USD_MONTH)
    return v, ev


def provenance(S, issued):
    """Layer 3 binding checks of the live environment against the student's issued parameters."""
    W = World(S)
    return {"cidr": int(S["vpc"]["cidr"] == f"10.{issued['cidr_octet']}.0.0/16"),
            "token": int(S["vpc"]["tags"].get("CourseToken") == issued["token"]),
            "port": int(W.listen_port() == issued["app_port"] or S["tg"]["port"] == issued["app_port"]),
            "bucket": int(S["bucket"]["name"].endswith(issued["bucket_suffix"]))}
