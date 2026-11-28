"""Generate CloudFormation submissions with a known defect set.

build_submission(params, defects, rng, style) -> dict with
  template      : CloudFormation template (dict, rendered to YAML on disk)
  deploy_params : declared parameter file (dict name -> value)
  drift_ops     : post-deployment console actions (list of op names)
  stale         : bool, live stack deployed from an earlier draft (without the scaling policy)
Stylistic variation (logical names, resource order, optional extras, parameterisation)
mimics the diversity of independently authored work.
"""
import copy, math, random
import spec

NAMES = {
    "vpc": ["VPC", "MainVPC", "ScaleShopVPC", "AppVpc", "CourseVPC"],
    "igw": ["IGW", "InternetGateway", "MainIGW", "Gateway"],
    "att": ["GatewayAttachment", "IGWAttachment", "VPCGatewayAttachment", "AttachGateway"],
    "puba": ["PublicSubnetA", "PublicSubnet1", "PubSubnetA", "WebSubnetA"],
    "pubb": ["PublicSubnetB", "PublicSubnet2", "PubSubnetB", "WebSubnetB"],
    "priva": ["PrivateSubnetA", "PrivateSubnet1", "AppSubnetA", "PrivSubnetA"],
    "privb": ["PrivateSubnetB", "PrivateSubnet2", "AppSubnetB", "PrivSubnetB"],
    "priva2": ["PrivateSubnetA2", "PrivateSubnet3", "AppSubnetC", "PrivSubnetA2"],
    "rt": ["PublicRouteTable", "PublicRT", "RouteTablePublic", "InternetRouteTable"],
    "route": ["PublicRoute", "DefaultRoute", "InternetRoute", "RouteToIGW"],
    "rta": ["PublicSubnetARouteAssoc", "PubARouteTableAssociation", "SubnetARouteAssociation", "RTAssocA"],
    "rtb": ["PublicSubnetBRouteAssoc", "PubBRouteTableAssociation", "SubnetBRouteAssociation", "RTAssocB"],
    "albsg": ["ALBSecurityGroup", "LoadBalancerSG", "AlbSG", "WebLBSecurityGroup"],
    "appsg": ["AppSecurityGroup", "AppServerSG", "InstanceSecurityGroup", "WebServerSG"],
    "dbsg": ["DBSecurityGroup", "DatabaseSG", "RDSSecurityGroup", "DbSG"],
    "extra": ["AppIngressExtra", "AppSGIngress", "InstanceIngressRule", "ExtraIngress"],
    "alb": ["ApplicationLoadBalancer", "LoadBalancer", "ALB", "WebALB"],
    "tg": ["TargetGroup", "AppTargetGroup", "WebTargetGroup", "ALBTargetGroup"],
    "lst": ["HTTPListener", "Listener", "ALBListener", "WebListener"],
    "role": ["InstanceRole", "AppRole", "EC2Role", "WebServerRole"],
    "prof": ["InstanceProfile", "AppInstanceProfile", "EC2InstanceProfile", "WebServerProfile"],
    "lt": ["LaunchTemplate", "AppLaunchTemplate", "WebLaunchTemplate", "ServerLaunchTemplate"],
    "asg": ["AutoScalingGroup", "AppASG", "WebServerGroup", "ASG"],
    "sp": ["CPUScalingPolicy", "ScalingPolicy", "TargetTrackingPolicy", "ScaleOutPolicy"],
    "dbsub": ["DBSubnetGroup", "DatabaseSubnetGroup", "RDSSubnetGroup", "DbSubnets"],
    "db": ["Database", "DBInstance", "RDSInstance", "AppDatabase"],
    "bucket": ["AssetsBucket", "StaticBucket", "S3Bucket", "WebAssets"],
    "bp": ["AssetsBucketPolicy", "BucketPolicy", "StaticBucketPolicy", "S3BucketPolicy"],
}


def R(x):
    return {"Ref": x}


def build_submission(p, defects, rng: random.Random, style=None):
    d = set(defects)
    st = style or {}
    n = {k: rng.choice(v) for k, v in NAMES.items()}
    octet, port, token = p["cidr_octet"], p["app_port"], p["token"]
    cidr = f"10.{octet}.0.0/16"
    params, res, deploy_params = {}, {}, {}
    drift_ops = []

    # ---- parameterisation choices (style) ---------------------------------------------
    param_itype = ("D21" in d) or rng.random() < 0.35
    param_multiaz = ("D14" in d) or ("D22" in d) or rng.random() < 0.25
    param_port = rng.random() < 0.5
    itype = rng.choice(["t3.micro", "t3.micro", "t3.small"])
    if "D09" in d:
        itype = "t3.medium"
    cap = spec.ALLOWED_INSTANCE.get(itype, spec.OTHER_INSTANCE_RPS.get(itype, 100.0))

    params["DBPassword"] = {"Type": "String", "NoEcho": True, "MinLength": 8,
                            "Description": "Master password for the database"}
    deploy_params["DBPassword"] = "Sc4leShop!" + token[:4]
    if param_itype:
        params["InstanceType"] = {"Type": "String", "Default": itype,
                                  "AllowedValues": ["t3.micro", "t3.small", "t3.medium"]}
        if "D21" in d:
            deploy_params["InstanceType"] = "t3.medium"
    if param_multiaz:
        params["MultiAZ"] = {"Type": "String", "Default": "false" if "D14" in d else "true",
                             "AllowedValues": ["true", "false"]}
        if "D22" in d:
            deploy_params["MultiAZ"] = "false"
    if param_port:
        params["AppPort"] = {"Type": "Number", "Default": port}
    port_ref = R("AppPort") if param_port else port
    if "D13" in d:
        params["AdminCidr"] = {"Type": "String", "Default": "0.0.0.0/0",
                               "Description": "CIDR allowed to SSH to instances"}

    # ---- network ----------------------------------------------------------------------
    res[n["vpc"]] = {"Type": "AWS::EC2::VPC", "Properties": {
        "CidrBlock": cidr, "EnableDnsSupport": True, "EnableDnsHostnames": True,
        "Tags": [{"Key": "CourseToken", "Value": token}, {"Key": "Name", "Value": f"scaleshop-{token[:4]}"}]}}
    res[n["igw"]] = {"Type": "AWS::EC2::InternetGateway"}
    res[n["att"]] = {"Type": "AWS::EC2::VPCGatewayAttachment",
                     "Properties": {"VpcId": R(n["vpc"]), "InternetGatewayId": R(n["igw"])}}
    sub = lambda k, third, az, pub: {"Type": "AWS::EC2::Subnet", "Properties": {
        "VpcId": R(n["vpc"]), "CidrBlock": f"10.{octet}.{third}.0/24", "AvailabilityZone": az,
        **({"MapPublicIpOnLaunch": True} if pub else {})}}
    res[n["puba"]] = sub("puba", 1, spec.AZS[0], True)
    res[n["pubb"]] = sub("pubb", 2, spec.AZS[1], True)
    res[n["priva"]] = sub("priva", 11, spec.AZS[0], False)
    res[n["privb"]] = sub("privb", 12, spec.AZS[1], False)
    if "D15" in d:
        res[n["priva2"]] = sub("priva2", 13, spec.AZS[0], False)
    res[n["rt"]] = {"Type": "AWS::EC2::RouteTable", "Properties": {"VpcId": R(n["vpc"])}}
    res[n["route"]] = {"Type": "AWS::EC2::Route", "DependsOn": n["att"], "Properties": {
        "RouteTableId": R(n["rt"]), "DestinationCidrBlock": "0.0.0.0/0", "GatewayId": R(n["igw"])}}
    if "D20" not in d:
        res[n["rta"]] = {"Type": "AWS::EC2::SubnetRouteTableAssociation",
                         "Properties": {"SubnetId": R(n["puba"]), "RouteTableId": R(n["rt"])}}
        res[n["rtb"]] = {"Type": "AWS::EC2::SubnetRouteTableAssociation",
                         "Properties": {"SubnetId": R(n["pubb"]), "RouteTableId": R(n["rt"])}}

    # ---- security groups --------------------------------------------------------------
    res[n["albsg"]] = {"Type": "AWS::EC2::SecurityGroup", "Properties": {
        "GroupDescription": "Load balancer ingress", "VpcId": R(n["vpc"]),
        "SecurityGroupIngress": [{"IpProtocol": "tcp", "FromPort": 80, "ToPort": 80, "CidrIp": "0.0.0.0/0"}]}}
    app_ing = [{"IpProtocol": "tcp", "FromPort": port_ref, "ToPort": port_ref,
                "SourceSecurityGroupId": R(n["albsg"])}]
    if "D01" in d:
        app_ing = [{"IpProtocol": "tcp", "FromPort": port_ref, "ToPort": port_ref, "CidrIp": "0.0.0.0/0"}]
    if "D02" in d:
        app_ing.append({"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "CidrIp": "0.0.0.0/0"})
    elif "D13" in d:
        app_ing.append({"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "CidrIp": R("AdminCidr")})
    elif rng.random() < 0.4:   # benign: SSH from inside the VPC only
        app_ing.append({"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "CidrIp": cidr})
    res[n["appsg"]] = {"Type": "AWS::EC2::SecurityGroup", "Properties": {
        "GroupDescription": "Application instances", "VpcId": R(n["vpc"]), "SecurityGroupIngress": app_ing}}
    if "D12" in d:
        res[n["extra"]] = {"Type": "AWS::EC2::SecurityGroupIngress", "Properties": {
            "GroupId": R(n["appsg"]), "IpProtocol": "tcp", "FromPort": port_ref, "ToPort": port_ref,
            "CidrIp": "0.0.0.0/0"}}
    db_src = {"SourceSecurityGroupId": R(n["albsg"] if "D17" in d else n["appsg"])}
    if "D03" in d or "D18" in d:
        db_src = {"CidrIp": "0.0.0.0/0"}
    res[n["dbsg"]] = {"Type": "AWS::EC2::SecurityGroup", "Properties": {
        "GroupDescription": "Database", "VpcId": R(n["vpc"]),
        "SecurityGroupIngress": [{"IpProtocol": "tcp", "FromPort": 3306, "ToPort": 3306, **db_src}]}}

    # ---- load balancer ----------------------------------------------------------------
    res[n["alb"]] = {"Type": "AWS::ElasticLoadBalancingV2::LoadBalancer", "Properties": {
        "Scheme": "internet-facing", "Type": "application",
        "Subnets": [R(n["puba"]), R(n["pubb"])], "SecurityGroups": [R(n["albsg"])]}}
    tg_port = 80 if "D16" in d else port_ref
    res[n["tg"]] = {"Type": "AWS::ElasticLoadBalancingV2::TargetGroup", "Properties": {
        "Port": tg_port, "Protocol": "HTTP", "VpcId": R(n["vpc"]), "TargetType": "instance",
        "HealthCheckPath": spec.APP_HEALTH_PATH, "HealthCheckIntervalSeconds": rng.choice([15, 30]),
        "HealthyThresholdCount": rng.choice([2, 3])}}
    res[n["lst"]] = {"Type": "AWS::ElasticLoadBalancingV2::Listener", "Properties": {
        "LoadBalancerArn": R(n["alb"]), "Port": 80, "Protocol": "HTTP",
        "DefaultActions": [{"Type": "forward", "TargetGroupArn": R(n["tg"])}]}}

    # ---- IAM --------------------------------------------------------------------------
    bucket_arn = {"Fn::Sub": "arn:aws:s3:::${%s}/*" % n["bucket"]}
    if "D06" in d:
        stmt = {"Effect": "Allow", "Action": "*", "Resource": "*"}
    else:
        stmt = rng.choice([{"Effect": "Allow", "Action": ["s3:GetObject"], "Resource": bucket_arn},
                           {"Effect": "Allow", "Action": "s3:GetObject", "Resource": bucket_arn}])
    res[n["role"]] = {"Type": "AWS::IAM::Role", "Properties": {
        "AssumeRolePolicyDocument": {"Version": "2012-10-17", "Statement": [
            {"Effect": "Allow", "Principal": {"Service": "ec2.amazonaws.com"}, "Action": "sts:AssumeRole"}]},
        "Policies": [{"PolicyName": "assets-read", "PolicyDocument": {"Version": "2012-10-17", "Statement": [stmt]}}]}}
    res[n["prof"]] = {"Type": "AWS::IAM::InstanceProfile", "Properties": {"Roles": [R(n["role"])]}}

    # ---- compute ----------------------------------------------------------------------
    fetch_script = ("D26" in d) or rng.random() < 0.2
    bucket_objects = {}
    if fetch_script:
        # bootstrap script kept in the student's bucket and fetched at boot; the port lives in the script
        boot_port = 8080 if "D26" in d else port
        bucket_objects["bootstrap.sh"] = "#!/bin/bash\n/opt/scaleshop/run --port %d\n" % boot_port
        user_data = {"Fn::Base64": {"Fn::Sub": "#!/bin/bash\nset -e\naws s3 cp s3://${%s}/bootstrap.sh /tmp/bootstrap.sh\nbash /tmp/bootstrap.sh\n" % n["bucket"]}}
    else:
        run_port = "${AppPort}" if param_port else str(port)
        user_data = {"Fn::Base64": {"Fn::Sub": "#!/bin/bash\nset -e\n/opt/scaleshop/run --port %s\n" % run_port}}
    res[n["lt"]] = {"Type": "AWS::EC2::LaunchTemplate", "Properties": {"LaunchTemplateData": {
        "ImageId": "ami-12c6146b", "InstanceType": R("InstanceType") if param_itype else itype,
        "SecurityGroupIds": [R(n["appsg"])],
        "IamInstanceProfile": {"Arn": {"Fn::GetAtt": [n["prof"], "Arn"]}},
        "MetadataOptions": {"HttpTokens": "required"} if rng.random() < 0.5 else {"HttpTokens": "optional"},
        "UserData": user_data}}}
    target = 90 if "D27" in d else rng.choice([50, 55, 60, 60, 65, 70])
    need = math.ceil(600.0 / (cap * target / 100.0))
    max_size = need + rng.choice([1, 2, 3, 4])
    if "D21" in d or "D09" in d:   # keep unapproved-type submissions within budget so they violate C1 only
        max_size = min(max_size, max(need, 12))
    if "D19" in d:
        max_size = 2
    if "D29" in d:
        max_size = rng.choice([150, 200, 250]) if itype == "t3.micro" else rng.choice([80, 100, 120])
    subnets = [R(n["priva"]), R(n["priva2"] if "D15" in d else n["privb"])]
    asg_props = {"MinSize": "2", "MaxSize": str(max_size), "DesiredCapacity": "2",
                 "VPCZoneIdentifier": subnets,
                 "LaunchTemplate": {"LaunchTemplateId": R(n["lt"]),
                                    "Version": {"Fn::GetAtt": [n["lt"], "LatestVersionNumber"]}},
                 "HealthCheckGracePeriod": rng.choice([30, 45, 60]) if "D28" in d else rng.choice([120, 180, 300])}
    if "D10" not in d:
        asg_props["TargetGroupARNs"] = [R(n["tg"])]
    if "D08" in d:
        if rng.random() < 0.5:
            asg_props["HealthCheckType"] = "EC2"
    else:
        asg_props["HealthCheckType"] = "ELB"
    asg_props["Tags"] = [{"Key": "Name", "Value": f"scaleshop-app-{token[:4]}", "PropagateAtLaunch": True}]
    res[n["asg"]] = {"Type": "AWS::AutoScaling::AutoScalingGroup", "Properties": asg_props}
    if "D11" not in d:
        res[n["sp"]] = {"Type": "AWS::AutoScaling::ScalingPolicy", "Properties": {
            "AutoScalingGroupName": R(n["asg"]), "PolicyType": "TargetTrackingScaling",
            "TargetTrackingConfiguration": {"PredefinedMetricSpecification": {
                "PredefinedMetricType": "ASGAverageCPUUtilization"}, "TargetValue": target}}}

    # ---- database ---------------------------------------------------------------------
    db_subnets = [R(n["puba"]), R(n["pubb"])] if "D03" in d else [R(n["priva"]), R(n["privb"])]
    res[n["dbsub"]] = {"Type": "AWS::RDS::DBSubnetGroup", "Properties": {
        "DBSubnetGroupDescription": "Database subnets", "SubnetIds": db_subnets}}
    multiaz = R("MultiAZ") if param_multiaz else ("D07" not in d)
    if param_multiaz and "D07" in d:
        multiaz = False
    db_props = {"Engine": "mysql", "DBInstanceClass": rng.choice(["db.t3.micro", "db.t3.small"]),
                "AllocatedStorage": "20", "MasterUsername": "scaleshop",
                "MasterUserPassword": R("DBPassword"), "MultiAZ": multiaz,
                "PubliclyAccessible": "D03" in d, "DBSubnetGroupName": R(n["dbsub"]),
                "VPCSecurityGroups": [R(n["dbsg"])], "BackupRetentionPeriod": rng.choice([1, 7])}
    if "D05" not in d:
        db_props["StorageEncrypted"] = True
    elif rng.random() < 0.5:
        db_props["StorageEncrypted"] = False
    res[n["db"]] = {"Type": "AWS::RDS::DBInstance", "DeletionPolicy": "Delete", "Properties": db_props}

    # ---- storage ----------------------------------------------------------------------
    bprops = {"BucketName": f"scaleshop-assets-{p['bucket_suffix']}"}
    if "D04" not in d:
        bprops["PublicAccessBlockConfiguration"] = {"BlockPublicAcls": True, "BlockPublicPolicy": True,
                                                    "IgnorePublicAcls": True, "RestrictPublicBuckets": True}
    if rng.random() < 0.5:
        bprops["BucketEncryption"] = {"ServerSideEncryptionConfiguration": [
            {"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]}
    if rng.random() < 0.3:
        bprops["VersioningConfiguration"] = {"Status": "Enabled"}
    res[n["bucket"]] = {"Type": "AWS::S3::Bucket", "Properties": bprops}
    if "D04" in d:
        res[n["bp"]] = {"Type": "AWS::S3::BucketPolicy", "Properties": {"Bucket": R(n["bucket"]),
            "PolicyDocument": {"Version": "2012-10-17", "Statement": [{"Sid": "PublicRead", "Effect": "Allow",
                "Principal": "*", "Action": "s3:GetObject", "Resource": bucket_arn}]}}}
    elif rng.random() < 0.4:
        res[n["bp"]] = {"Type": "AWS::S3::BucketPolicy", "Properties": {"Bucket": R(n["bucket"]),
            "PolicyDocument": {"Version": "2012-10-17", "Statement": [{"Sid": "RoleRead", "Effect": "Allow",
                "Principal": {"AWS": {"Fn::GetAtt": [n["role"], "Arn"]}}, "Action": "s3:GetObject",
                "Resource": bucket_arn}]}}}

    # ---- assemble (random resource order) -----------------------------------------------
    keys = list(res)
    if st.get("shuffle", True):
        rng.shuffle(keys)
    tpl = {"AWSTemplateFormatVersion": "2010-09-09",
           "Description": rng.choice(["ScaleShop three-tier deployment", "Coursework: ScaleShop on AWS",
                                      "Three-tier web app (ALB + ASG + RDS)", "ScaleShop stack"]),
           "Parameters": params, "Resources": {k: res[k] for k in keys}}
    if rng.random() < 0.6:
        tpl["Outputs"] = {"LoadBalancerDNS": {"Value": {"Fn::GetAtt": [n["alb"], "DNSName"]}}}

    if "D23" in d:
        drift_ops.append("open_ssh_world")
    if "D24" in d:
        drift_ops.append("make_bucket_public")
    return {"template": tpl, "deploy_params": deploy_params, "drift_ops": drift_ops,
            "stale": "D25" in d, "names": n, "bucket_objects": bucket_objects}


def add_checkov_suppressions(tpl, failing_ids_by_resource):
    """Checker gaming: add Metadata.checkov.skip entries for checks the student saw failing."""
    t = copy.deepcopy(tpl)
    for rname, ids in failing_ids_by_resource.items():
        if rname not in t["Resources"] or not ids:
            continue
        md = t["Resources"][rname].setdefault("Metadata", {})
        md["checkov"] = {"skip": [{"id": i, "comment": "Not applicable for this coursework"} for i in sorted(ids)]}
    return t
