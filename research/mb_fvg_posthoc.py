"""Post hoc (after mb_fvg_prereg.md's results were seen): where do the stand-alone trades lose? Explains, never selects.

For stage 2's trades: the underlying's move in bp, and the option's return at mid with no cost, next to mid1 and taker.
    python research/mb_fvg_posthoc.py        # -> research/mb_fvg_out/posthoc.json
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mb_fvg as x  # noqa: E402


def main():
    sess, out = x.load_quotes(), {}
    for side in ("long", "short"):
        S = [s.mirror() for s in sess] if side == "short" else sess
        right, sgn = ("P", -1) if side == "short" else ("C", 1)
        rows = {t: [] for t in x.TESTS}
        for s in S:
            sig = x.signals(s)
            for t in x.TESTS:
                free = 0
                for j, stop, atr in sig[t]:
                    if j < free or atr <= 0:
                        continue
                    v = x.trade_opt(s, j, x.dist_of(s.c[j - 1], stop, atr), right)
                    if v is None:
                        continue
                    free = v[2]
                    q, r, e = s.opt, j + 1, v[2]
                    k = int(np.argmin(np.abs(q["strikes"] - q["spot"][j])))
                    b, a = (q["cb"], q["ca"]) if right == "C" else (q["pb"], q["pa"])
                    m0, m1 = (b[k, r] + a[k, r]) / 2, (b[k, e] + a[k, e]) / 2
                    rows[t].append((s.day, sgn * (q["spot"][e] / q["spot"][r] - 1) * 1e4, (m1 / m0 - 1) * 100,
                                    v[0]["mid1"] * 100, m0 / q["spot"][r] * 1e4, e - r))
        out[side] = {}
        for t, rs in rows.items():
            d = [r[0] for r in rs]
            f = lambda i: dict(zip(("mean", "t"), (round(z, 2) for z in x.cluster_t([r[i] for r in rs], d))))
            out[side][t] = {"n": len(rs), "underlying_bp": f(1), "option_at_mid_pct": f(2), "option_mid1_pct": f(3),
                            "premium_bp_median": round(float(np.median([r[4] for r in rs])), 1),
                            "hold_min_mean": round(float(np.mean([r[5] for r in rs])), 1)}
    x.OUT.mkdir(exist_ok=True)
    (x.OUT / "posthoc.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
