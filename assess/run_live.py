"""Worker: deploy a shard of submissions into moto and record live-layer outcomes.
usage: python run_live.py <corpus_json_dir> <out_dir> <shard_index> <n_shards> [prefix_filter]
"""
import json, os, sys, time, traceback, warnings, logging
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
os.environ.update(AWS_ACCESS_KEY_ID="testing", AWS_SECRET_ACCESS_KEY="testing", AWS_DEFAULT_REGION="us-east-1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boto3
from moto import mock_aws
import spec, live

src, out, i, n = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
pref = sys.argv[5] if len(sys.argv) > 5 else ""
files = sorted(f for f in os.listdir(src) if f.endswith(".json") and f.startswith(pref))
mine = [f for k, f in enumerate(files) if k % n == i]
os.makedirs(out, exist_ok=True)
fo = open(os.path.join(out, f"live_{pref or 'all'}_{i}.jsonl"), "w")
RESET = 60
t0 = time.time()
for b in range(0, len(mine), RESET):
    with mock_aws():
        sess = boto3.Session(region_name="us-east-1")
        for f in mine[b:b + RESET]:
            rec = json.load(open(os.path.join(src, f)))
            sid = rec["id"]
            issued = spec.issue_params(rec["student"])
            r = {"id": sid}
            try:
                dep = live.deploy(rec, "s" + sid.replace("_", "-"), sess)
                S = live.snapshot("s" + sid.replace("_", "-"), sess)
                r["deploy"] = dep["status"]
                v0, ev0 = live.probes(S, isolate=False)
                v1, ev1 = live.probes(S, isolate=True)
                r.update(e2e=v0, iso=v1, ev=ev0, ev_iso=ev1, prov=live.provenance(S, issued))
                if os.environ.get("SAVE_SNAPSHOT") == "1":
                    r["snapshot"] = S
                r["probe_version"] = live.PROBE_VERSION
            except Exception as e:
                r["deploy"] = "FAILED"
                r["error"] = (type(e).__name__ + ": " + str(e))[:400]
            fo.write(json.dumps(r) + "\n"); fo.flush()
fo.close()
open(os.path.join(out, f"done_{pref or 'all'}_{i}.txt"), "w").write(f"{len(mine)} {time.time()-t0:.1f}")
