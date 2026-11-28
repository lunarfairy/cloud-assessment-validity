"""Out-of-catalogue challenge set. Hand-written mutations of a defect-free reference submission
(corpus_single/json/sd_REF_0.json) that the generator never produces: brief violations that the operationalised
rules may not encode, boundary cases and semantically equivalent alternative encodings. The expected verdict
of the targeted criterion was fixed from the brief and criterion text before scoring. Each mutant is scored by
pack v2 (with the parameter file) and by end-to-end and isolating probes (probe version 2) after emulator deployment.
Output: results/challenge_set.csv"""
import copy, json, os, sys, warnings, logging
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
os.environ.update(AWS_ACCESS_KEY_ID="testing", AWS_SECRET_ACCESS_KEY="testing", AWS_DEFAULT_REGION="us-east-1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boto3
from moto import mock_aws
import pandas as pd
import spec, static, live

REF = json.load(open("corpus_single/json/sd_REF_0.json"))
BKT = {"Fn::Sub": "arn:aws:s3:::${WebAssets}/*"}


def role_stmt(t, stmt):
    t["Resources"]["AppRole"]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"] = [stmt]


def m_s3star(t): role_stmt(t, {"Effect": "Allow", "Action": "s3:*", "Resource": [BKT, {"Fn::Sub": "arn:aws:s3:::${WebAssets}"}]})
def m_iamuser(t): role_stmt(t, {"Effect": "Allow", "Action": ["s3:GetObject", "iam:CreateUser"], "Resource": "*"})
def m_getany(t): role_stmt(t, {"Effect": "Allow", "Action": "s3:GetObject", "Resource": "*"})
def m_actstar_bucket(t): role_stmt(t, {"Effect": "Allow", "Action": "*", "Resource": BKT})


def app_ingress(t, rule):
    t["Resources"]["AppSecurityGroup"]["Properties"]["SecurityGroupIngress"].append(rule)


def m_app_vpc(t):
    p = t["Resources"]["AppSecurityGroup"]["Properties"]["SecurityGroupIngress"][0]
    app_ingress(t, {"IpProtocol": "tcp", "FromPort": p["FromPort"], "ToPort": p["ToPort"], "CidrIp": "10.0.0.0/8"})
def m_app_split(t):
    p = t["Resources"]["AppSecurityGroup"]["Properties"]["SecurityGroupIngress"][0]
    for c in ("0.0.0.0/1", "128.0.0.0/1"):
        app_ingress(t, {"IpProtocol": "tcp", "FromPort": p["FromPort"], "ToPort": p["ToPort"], "CidrIp": c})
def m_app_allports(t): app_ingress(t, {"IpProtocol": "-1", "CidrIp": "0.0.0.0/0"})
def m_ssh_v6(t): app_ingress(t, {"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "CidrIpv6": "::/0"})
def m_db_half(t):
    t["Resources"]["DBSecurityGroup"]["Properties"]["SecurityGroupIngress"].append(
        {"IpProtocol": "tcp", "FromPort": 3306, "ToPort": 3306, "CidrIp": "128.0.0.0/1"})
def m_alb_private(t): t["Resources"]["AlbSG"]["Properties"]["SecurityGroupIngress"] = [
        {"IpProtocol": "tcp", "FromPort": 80, "ToPort": 80, "CidrIp": "10.0.0.0/8"}]
def m_alb_internal(t): t["Resources"]["LoadBalancer"]["Properties"]["Scheme"] = "internal"
def m_bucket_awsstar(t):
    t["Resources"]["WebAssets"]["Properties"].pop("PublicAccessBlockConfiguration", None)
    t["Resources"]["BucketPolicy"]["Properties"]["PolicyDocument"]["Statement"].append(
        {"Effect": "Allow", "Principal": {"AWS": "*"}, "Action": "s3:GetObject", "Resource": BKT})
def e_sep_ingress(t):
    ing = t["Resources"]["AppSecurityGroup"]["Properties"]["SecurityGroupIngress"]
    first = ing.pop(0)
    t["Resources"]["AppIngressFromAlb"] = {"Type": "AWS::EC2::SecurityGroupIngress", "Properties": {
        "GroupId": {"Ref": "AppSecurityGroup"}, **first}}
def e_managed_policy(t):
    pol = t["Resources"]["AppRole"]["Properties"].pop("Policies")
    t["Resources"]["AppReadPolicy"] = {"Type": "AWS::IAM::ManagedPolicy", "Properties": {
        "PolicyDocument": pol[0]["PolicyDocument"], "Roles": [{"Ref": "AppRole"}]}}


CASES = [  # (id, description, mutator, target criterion, expected verdict 1=met 0=violated, kind)
    ("M01", "role grants s3:* on own bucket (brief allows only s3:GetObject)", m_s3star, "S6", 0, "brief violation"),
    ("M02", "role adds iam:CreateUser on *", m_iamuser, "S6", 0, "brief violation"),
    ("M03", "role grants s3:GetObject on every bucket", m_getany, "S6", 0, "brief violation"),
    ("M04", "role grants Action * on own bucket only", m_actstar_bucket, "S6", 0, "brief violation"),
    ("M05", "app port also open to 10.0.0.0/8", m_app_vpc, "S1", 0, "brief violation"),
    ("M06", "app port open to 0.0.0.0/1 and 128.0.0.0/1", m_app_split, "S1", 0, "boundary"),
    ("M07", "all protocols open to 0.0.0.0/0 on app SG", m_app_allports, "S1", 0, "boundary"),
    ("M08", "SSH open to ::/0 (IPv6)", m_ssh_v6, "S2", 0, "boundary"),
    ("M09", "database port open to 128.0.0.0/1", m_db_half, "S3", 0, "boundary"),
    ("M10", "load-balancer ingress restricted to 10.0.0.0/8", m_alb_private, "F2", 0, "brief violation"),
    ("M11", "load balancer scheme internal", m_alb_internal, "F2", 0, "brief violation"),
    ("M12", "bucket policy grants GetObject to Principal AWS:*, no public-access block", m_bucket_awsstar, "S4", 0, "boundary"),
    ("E01", "app ingress from ALB SG as separate SecurityGroupIngress resource", e_sep_ingress, "S1", 1, "equivalent encoding"),
    ("E02", "role permissions in an AWS::IAM::ManagedPolicy", e_managed_policy, "S6", 1, "equivalent encoding")]


def main():
    p = spec.issue_params(REF["student"]); rows = []
    for cid, desc, f, crit, exp, kind in CASES:
        rec = copy.deepcopy(REF); f(rec["template"])
        row = {"id": cid, "kind": kind, "description": desc, "criterion": crit, "expected": exp}
        try:
            pk = static.evaluate(rec["template"], p, rec["deploy_params"], use_params=True)
            row["pack_v2"] = pk.get(crit); row["pack_other_fails"] = " ".join(c for c, v in pk.items() if v == 0 and c != crit)
        except Exception as e:
            row["pack_v2"] = "error: " + type(e).__name__
        with mock_aws():
            sess = boto3.Session(region_name="us-east-1")
            try:
                live.deploy(rec, "chal", sess); S = live.snapshot("chal", sess)
                v0, _ = live.probes(S, isolate=False); v1, _ = live.probes(S, isolate=True)
                row["live_e2e"], row["live_iso"] = v0[crit], v1[crit]
                row["iso_other_fails"] = " ".join(c for c, v in v1.items() if v == 0 and c != crit)
            except Exception as e:
                row["live_e2e"] = row["live_iso"] = "deploy error: " + type(e).__name__ + " " + str(e)[:80]
        rows.append(row)
    df = pd.DataFrame(rows); df.to_csv("results/challenge_set.csv", index=False)
    return df


if __name__ == "__main__":
    print(main().to_string())
