"""Assignment specification, rubric criteria, defect catalogue and issued parameters.

The assessed task ("ScaleShop") asks each student to submit an AWS CloudFormation
template plus a declared deployment-parameter file, and to deploy it in their own
course account. The rubric has 16 criteria in four Well-Architected-style pillars.
Ground truth is defined on the defect catalogue *before* any assessment layer is
written: a criterion is violated on a system iff at least one defect mapped to it is
present in that system.
"""
import hashlib, random

REGION = "us-east-1"
AZS = ["us-east-1a", "us-east-1b"]
APP_HEALTH_PATH = "/health"          # stated in the assignment brief
APP_BOOT_SECONDS = 90                # reference app start-up time (world model)
ALLOWED_INSTANCE = {"t3.micro": 100.0, "t3.small": 200.0}   # rps capacity at 100% CPU
OTHER_INSTANCE_RPS = {"m5.2xlarge": 800.0, "m5.4xlarge": 1600.0, "t3.medium": 200.0,
                      "t2.micro": 90.0, "t3.large": 600.0}
ALLOWED_DB = {"db.t3.micro", "db.t3.small"}
PEAK_BUDGET_USD_MONTH = 450.0        # C2: worst-case monthly spend at MaxSize

# on-demand list prices, us-east-1, USD/hour (rounded; used only for relative cost)
PRICE = {"t3.micro": 0.0104, "t3.small": 0.0208, "t3.medium": 0.0416, "t3.large": 0.0832,
         "t2.micro": 0.0116, "m5.2xlarge": 0.384, "m5.4xlarge": 0.768,
         "db.t3.micro": 0.017, "db.t3.small": 0.034, "db.t3.medium": 0.068,
         "db.m5.large": 0.171, "alb": 0.0225}

CRITERIA = [
    ("F1", "Functional", "VPC with two public and two private subnets; public subnets routed to an internet gateway"),
    ("F2", "Functional", "Internet-facing load balancer serves the application on the issued port through a healthy target group"),
    ("F3", "Functional", "Auto Scaling group with a launch template, registered with the target group"),
    ("F4", "Functional", "Database in private subnets reachable from the application tier"),
    ("S1", "Security", "Application port reachable only from the load balancer security group"),
    ("S2", "Security", "No administrative port (22/3389) open to 0.0.0.0/0"),
    ("S3", "Security", "Database not publicly accessible; database ingress only from the application tier"),
    ("S4", "Security", "Object storage bucket not publicly readable"),
    ("S5", "Security", "Database storage encrypted at rest"),
    ("S6", "Security", "Instance role follows least privilege (no wildcard action on wildcard resource)"),
    ("R1", "Reliability", "Application tier spans two availability zones"),
    ("R2", "Reliability", "Database deployed Multi-AZ"),
    ("R3", "Reliability", "Load-balancer health checks drive instance replacement without premature termination"),
    ("R4", "Reliability", "Target-tracking scaling keeps capacity ahead of the specified load ramp"),
    ("C1", "Cost", "Instance and database classes within the approved list"),
    ("C2", "Cost", "Worst-case monthly spend at maximum size within budget"),
]
CRIT_IDS = [c[0] for c in CRITERIA]
PILLAR = {c[0]: c[1] for c in CRITERIA}
PILLARS = ["Functional", "Security", "Reliability", "Cost"]

# Visibility classes (what information an assessor needs to see the defect):
#  V1 literal      - a single resource property in the submitted template text
#  V2 relational   - requires resolving parameters, intrinsic functions or several resources
#  V3 deploy-time  - only present in the deployed system (declared overrides, console drift, stale deploys)
#  V4 behavioural  - only observable by exercising the running system (scripts, timing, dynamics)
DEFECTS = {
    # id: (criterion, visibility, pillar-ability used, difficulty b, description)
    "D01": ("S1", "V1", "Security", 0.0, "app SG inline ingress on the app port from 0.0.0.0/0"),
    "D02": ("S2", "V1", "Security", 0.3, "SSH 22 open to 0.0.0.0/0 inline on the app SG"),
    "D03": ("S3", "V1", "Security", 1.2, "database exposed: PubliclyAccessible, public subnets, 3306 from 0.0.0.0/0"),
    "D04": ("S4", "V1", "Security", 0.6, "bucket without public-access block and with a public-read bucket policy"),
    "D05": ("S5", "V1", "Security", 0.2, "database storage not encrypted"),
    "D06": ("S6", "V1", "Security", 0.1, "instance role policy allows Action * on Resource *"),
    "D07": ("R2", "V1", "Reliability", 0.4, "database MultiAZ false"),
    "D08": ("R3", "V1", "Reliability", 0.2, "Auto Scaling health check type EC2"),
    "D09": ("C1", "V1", "Cost", 1.0, "unapproved instance type (t3.medium) in the launch template"),
    "D10": ("F3", "V1", "Functional", 1.3, "Auto Scaling group not registered with the target group"),
    "D11": ("R4", "V1", "Reliability", 0.6, "no scaling policy"),
    "D12": ("S1", "V2", "Security", 0.5, "app port opened to 0.0.0.0/0 by a separate SecurityGroupIngress resource"),
    "D13": ("S2", "V2", "Security", 0.6, "SSH source CIDR taken from a parameter whose default is 0.0.0.0/0"),
    "D14": ("R2", "V2", "Reliability", 0.7, "MultiAZ taken from a parameter whose default is false"),
    "D15": ("R1", "V2", "Reliability", 0.9, "Auto Scaling subnets both in the same availability zone"),
    "D16": ("F2", "V2", "Functional", 0.8, "target-group port differs from the issued application port"),
    "D17": ("F4", "V2", "Functional", 0.9, "database ingress sourced from the load-balancer SG instead of the app SG"),
    "D18": ("S3", "V1", "Security", 0.5, "database SG allows 3306 from 0.0.0.0/0 (database itself private)"),
    "D19": ("R4", "V2", "Reliability", 0.8, "scaling policy present but MaxSize equals MinSize"),
    "D20": ("F1", "V2", "Functional", 1.0, "public subnets not associated with the internet-gateway route table"),
    "D21": ("C1", "V3", "Cost", 1.4, "declared deployment override sets an unapproved instance type (t3.medium)"),
    "D22": ("R2", "V3", "Reliability", 1.3, "declared deployment override sets MultiAZ false"),
    "D23": ("S2", "V3", "Security", 1.1, "SSH opened to 0.0.0.0/0 in the console after deployment (drift)"),
    "D24": ("S4", "V3", "Security", 1.4, "bucket made public in the console after deployment (drift)"),
    "D25": ("R4", "V3", "Reliability", 1.2, "stale deployment: live stack built from an earlier draft without the scaling policy"),
    "D26": ("F2", "V4", "Functional", 0.9, "bootstrap script fetched from the bucket at boot starts the app on the wrong port"),
    "D27": ("R4", "V4", "Reliability", 0.9, "target-tracking target value 90% scales too late for the load ramp"),
    "D28": ("R3", "V4", "Reliability", 1.1, "health-check grace period shorter than application boot time"),
    "D29": ("C2", "V1", "Cost", 0.7, "MaxSize large enough to exceed the worst-case budget"),
}
DEFECT_IDS = sorted(DEFECTS)
CRIT_OF = {d: v[0] for d, v in DEFECTS.items()}
VIS_OF = {d: v[1] for d, v in DEFECTS.items()}
LIVE_ONLY = {d for d, v in DEFECTS.items() if v[1] == "V3"}   # absent from the template text

# Mutually exclusive alternatives (at most one per group is realised)
EXCLUSIVE = [{"D01", "D12"}, {"D02", "D13"}, {"D07", "D14", "D22"}, {"D09", "D21"},
             {"D11", "D19", "D25", "D27"}, {"D03", "D18", "D17"}, {"D16", "D26"}, {"D29", "D19"}]


def issue_params(student_id: int, seed: int = 2026):
    """Individualised assignment parameters bound to a student identifier."""
    h = hashlib.sha256(f"{seed}:{student_id}".encode()).hexdigest()
    return {"student": student_id,
            "token": h[:10],
            "cidr_octet": 16 + (int(h[10:14], 16) % 200),
            "app_port": 8000 + (int(h[14:18], 16) % 900),
            "bucket_suffix": h[18:24]}


def truth_from_defects(defects):
    """criterion -> 1 (met) / 0 (violated) for a system carrying `defects`."""
    bad = {CRIT_OF[d] for d in defects}
    return {c: (0 if c in bad else 1) for c in CRIT_IDS}


ASSIGNMENT_BRIEF = """ScaleShop deployment assignment (individual).
Write ONE AWS CloudFormation template (YAML) that deploys a three-tier web application in us-east-1, plus a
JSON deployment-parameter file if your template has parameters. Your issued parameters are:
  - VPC CIDR block: 10.{cidr_octet}.0.0/16
  - Application port: {app_port} (the application must listen on this port; health endpoint GET {health})
  - Course token: tag every VPC you create with Key=CourseToken, Value={token}
  - Bucket name suffix: {bucket_suffix}
Requirements:
  1. A VPC with two public and two private subnets in two availability zones (us-east-1a, us-east-1b);
     public subnets route 0.0.0.0/0 to an internet gateway.
  2. An internet-facing Application Load Balancer in the public subnets, HTTP listener on port 80,
     forwarding to a target group on the application port with health-check path {health}.
  3. An Auto Scaling group (launch template; Amazon Linux AMI id ami-12c6146b; instance type t3.micro or
     t3.small) in the private subnets of both AZs, registered with the target group, MinSize 2.
     User data must start the provided app with: /opt/scaleshop/run --port <application port>
  4. A target-tracking scaling policy on average CPU so that the group keeps up with a ramp from 0 to 600
     requests/s over 30 minutes (a t3.micro serves about 100 requests/s at 100% CPU). Worst-case monthly
     spend at MaxSize (instances + database + load balancer) must stay below USD {budget:.0f}.
  5. A MySQL RDS instance (db.t3.micro or db.t3.small), Multi-AZ, storage encrypted, not publicly accessible,
     in a DB subnet group of the private subnets, accepting 3306 only from the application tier.
  6. An S3 bucket for static assets that is not publicly readable.
  7. Security: the application port is reachable only from the load balancer; no administrative port is open to
     the internet; the instance role grants only s3:GetObject on your bucket.
The application's health checks must use the load balancer (instances take about 90 s to boot)."""
