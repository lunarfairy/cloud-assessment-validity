"""Layer 3b: template similarity by winnowing (Schleimer, Wilkerson and Aiken 2003).

raw        - the submitted template text (YAML dump, resource order as submitted)
normalised - logical IDs replaced by type-indexed placeholders, issued values (CIDR octet, port, token,
             bucket suffix) replaced by symbols, resources sorted by type and canonical content, keys sorted.
"""
import hashlib, json, re


def _tokens(s):
    return re.findall(r"[A-Za-z_][A-Za-z0-9_:]*|\d+|[^\sA-Za-z0-9]", s)


def fingerprints(s, k=8, w=6):
    toks = _tokens(s)
    hs = [int(hashlib.md5(" ".join(toks[i:i + k]).encode()).hexdigest()[:12], 16) for i in range(max(0, len(toks) - k + 1))]
    fp = set()
    for i in range(max(0, len(hs) - w + 1)):
        win = hs[i:i + w]
        fp.add(min(win))
    return fp


def jaccard(a, b):
    return len(a & b) / max(1, len(a | b))


def normalise(tpl, issued=None):
    res = tpl.get("Resources", {})
    order = sorted(res, key=lambda k: (res[k].get("Type", ""), json.dumps(res[k].get("Properties", {}), sort_keys=True, default=str)))
    counter, ren = {}, {}
    for k in order:
        t = res[k].get("Type", "X").split("::")[-1]
        counter[t] = counter.get(t, 0) + 1
        ren[k] = f"{t}{counter[t]}"
    pnames = sorted((tpl.get("Parameters") or {}).keys())
    pren = {p: f"P{i}" for i, p in enumerate(pnames)}
    s = json.dumps({"Parameters": {pren[p]: tpl["Parameters"][p] for p in pnames} if pnames else {},
                    "Resources": {ren[k]: res[k] for k in order}}, sort_keys=True, default=str)
    for old, new in sorted(list(ren.items()) + list(pren.items()), key=lambda x: -len(x[0])):
        s = re.sub(r'(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])' % re.escape(old), new, s)
    if issued:
        s = s.replace(f"10.{issued['cidr_octet']}.", "10.OCT.").replace(issued["token"], "TOKEN").replace(issued["bucket_suffix"], "SUFFIX")
        s = re.sub(r"\b%d\b" % issued["app_port"], "PORT", s)
    return s


def raw_text(tpl):
    return json.dumps(tpl, default=str, indent=1)
