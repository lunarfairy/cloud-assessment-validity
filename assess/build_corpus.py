"""Build the synthetic submission corpus (honest, naive copy, adapted copy, contract) under corpus/."""
import json, os, random, re, sys
import numpy as np
import yaml
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec, generator, cohort

N_HONEST, N_OTHER = 800, 300


def save_sub(root, sid, sub, meta):
    rec = {"id": sid, **meta, "template": sub["template"], "deploy_params": sub["deploy_params"],
           "drift_ops": sub["drift_ops"], "stale": sub["stale"], "names": sub["names"],
           "bucket_objects": sub.get("bucket_objects", {})}
    with open(f"{root}/json/{sid}.json", "w") as f:
        json.dump(rec, f)
    with open(f"{root}/yaml/{sid}.yaml", "w") as f:
        yaml.safe_dump(sub["template"], f, sort_keys=False)
    return rec


def retarget(rec, src_p, dst_p, full=True):
    """Copy another student's submission. Naive copy: only the (globally unique) bucket name is changed so that
    the stack deploys; adapted copy: every issued value is replaced by the copier's own."""
    s = json.dumps({k: rec[k] for k in ["template", "deploy_params", "drift_ops", "stale", "names", "bucket_objects"]})
    s = s.replace(src_p["bucket_suffix"], dst_p["bucket_suffix"])
    if full:
        s = s.replace(f'10.{src_p["cidr_octet"]}.', f'10.{dst_p["cidr_octet"]}.').replace(src_p["token"], dst_p["token"])
        s = re.sub(r"\b%d\b" % src_p["app_port"], str(dst_p["app_port"]), s)
    return json.loads(s)


def build(root="corpus", seed=20261104):
    os.makedirs(f"{root}/json", exist_ok=True); os.makedirs(f"{root}/yaml", exist_ok=True)
    subs = {}
    rng = np.random.default_rng(seed)
    th, disc, U, g = cohort.draw_abilities(N_HONEST, rng)
    for i in range(N_HONEST):
        sid, p = f"h{i:04d}", spec.issue_params(i)
        dset = cohort.sample_defects(th[i], disc[i], rng)
        sub = generator.build_submission(p, dset, random.Random(int(rng.integers(1e9))))
        subs[sid] = save_sub(root, sid, sub, {"scenario": "honest", "student": i, "source": None, "defects": sorted(dset),
                                               "theta": th[i].tolist(), "disc": float(disc[i]), "U": float(U[i]), "g": float(g[i])})
    thc, discc, Uc, gc = cohort.draw_abilities(N_OTHER, rng)
    for j in range(N_OTHER):
        stu, dp = 2000 + j, spec.issue_params(2000 + j)
        scen = "copy_naive" if j < 100 else ("copy_adapted" if j < 200 else "contract")
        tau_def = cohort.sample_defects(thc[j], discc[j], rng)        # counterfactual unaided work
        meta = {"scenario": scen, "student": stu, "theta": thc[j].tolist(), "disc": float(discc[j]), "U": float(Uc[j]),
                "g": float(gc[j]), "tau_defects": sorted(tau_def)}
        if scen == "contract":
            dset = cohort.sample_defects(np.full(4, 2.5), 2.5, rng)
            sub = generator.build_submission(dp, dset, random.Random(int(rng.integers(1e9))))
            meta.update(source=None, defects=sorted(dset))
        else:
            src = f"h{int(rng.integers(N_HONEST)):04d}"
            srec = subs[src]
            sub = retarget(srec, spec.issue_params(srec["student"]), dp, full=(scen == "copy_adapted"))
            meta.update(source=src, defects=srec["defects"])
        subs[f"c{j:04d}"] = save_sub(root, f"c{j:04d}", sub, meta)
    return subs


if __name__ == "__main__":
    s = build()
    print(len(s))
