from datetime import datetime, timezone
from desk import morning as M

def series(start, path):
    out, ts, p = [], start, path[0]
    for q in path:
        o, c = p, q; out.append((ts, o, max(o, c)*1.01, min(o, c)*0.99, c)); p = q; ts += 60
    return out

t0 = int(datetime(2026, 11, 27, 5, 0, tzinfo=timezone.utc).timestamp())
sig = lambda name, ts, px, score=82: {"ts": datetime.fromtimestamp(ts, timezone.utc).isoformat(), "pool": name,
       "token": name, "name": name, "price": px, "liq": 40000, "score": score}
a = [1.0]*5 + [0.95, 0.9, 0.82] + [0.9 + i*0.08 for i in range(60)] + [5.0 - i*0.1 for i in range(30)]
b = [1.0]*5 + [0.9, 0.81] + [0.75, 0.7, 0.55, 0.5]
c = [1.0 + i*0.01 for i in range(40)]
d = [1.0]*5 + [0.6]
ser = {"A": series(t0, a), "B": series(t0 + 600, b), "C": series(t0, c), "D": series(t0, d)}
sigs = [sig("A", t0 + 120, 1.0), sig("B", t0 + 700, 1.0, 74), sig("C", t0 + 60, 1.0), sig("D", t0 + 60, 1.0)]
trades, skipped = M.simulate(sigs, ser, 1000.0, t0 + 6*3600, t0 + 8*3600)
got = {t["name"]: t["reason"] for t in trades}
assert got["A"] == "trail" and got["B"].startswith("stop"), got
assert {s["name"]: w for s, w in skipped} == {"C": "no dip", "D": "crash -40%"}, skipped
ledger = {"cash": 1000 + sum(t["pnl"] for t in trades), "trades": trades, "nights": ["x"]}
md, _ = M.report("x", trades, skipped, {}, ledger, 1000.0)
print(md); print("OK")
