"""Compare results/reproduced_full.json with results/summary.json leaf by leaf.
Numbers must agree to a relative tolerance of 1e-9 (absolute 1e-12); strings and booleans exactly.
Exit code 0 iff every summary.json leaf is reproduced. Usage: python assess/diff_results.py [reproduced] [reference]"""
import json, math, sys


def leaves(o, p=""):
    if isinstance(o, dict):
        for k, v in o.items(): yield from leaves(v, f"{p}/{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o): yield from leaves(v, f"{p}[{i}]")
    else:
        yield p, o


def same(a, b):
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None or isinstance(a, str) or isinstance(b, str):
        return a == b or (isinstance(a, (int, float)) and isinstance(b, (int, float)) and a == b)
    if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
        return True
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


def main(rep="results/reproduced_full.json", ref="results/summary.json"):
    R = dict(leaves(json.load(open(rep)))); S = dict(leaves(json.load(open(ref))))
    missing = [k for k in S if k not in R]
    bad = [(k, S[k], R[k]) for k in S if k in R and not same(S[k], R[k])]
    print(f"reference leaves {len(S)}; reproduced {len(S) - len(missing) - len(bad)}; missing {len(missing)}; differing {len(bad)}")
    blocks = sorted({k.split("/")[1].split("[")[0] for k, *_ in bad} | {k.split("/")[1].split("[")[0] for k in missing})
    print("blocks with problems:", blocks)
    for k, a, b in bad[:20]: print("  DIFF", k, a, b)
    for k in missing[:20]: print("  MISSING", k)
    return 0 if not (missing or bad) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
