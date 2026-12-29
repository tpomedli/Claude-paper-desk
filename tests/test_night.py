import json, os, tempfile
from datetime import datetime
from desk import common, morning as M, night as N

at = lambda *a: datetime(*a, tzinfo=common.TZ)
# window: before, during and after the night
assert N.window(at(2026, 12, 29, 20, 0)) == (at(2026, 12, 29, 22, 0), at(2026, 12, 30, 6, 5))
assert N.window(at(2026, 12, 30, 3, 0)) == (at(2026, 12, 29, 22, 0), at(2026, 12, 30, 6, 5))
assert N.window(at(2026, 12, 30, 11, 0)) == (at(2026, 12, 30, 22, 0), at(2026, 12, 31, 6, 5))

with tempfile.TemporaryDirectory() as d:
    common.ROOT = M.ROOT = d
    M.TEST = False
    for k in ("2026-12-26", "2026-12-27", "2026-12-28", "test"):
        os.makedirs(f"{d}/data/{k}")
        json.dump([] if k != "2026-12-27" else [{"pool": "P", "token": "P", "name": "P", "price": 1.0, "liq": 40000,
                  "score": 82, "ts": at(2026, 12, 27, 23, 0).isoformat()}], open(f"{d}/data/{k}/signals.json", "w"))
    seen = []
    def fake(path, params=None, strict=False, **k):
        assert strict
        seen.append(params["before_timestamp"])
        t0 = int(at(2026, 12, 27, 22, 55).timestamp())
        px = [1.0] * 10 + [0.8] + [0.8 + i * .05 for i in range(40)] + [1.5] * 5
        return {"data": {"attributes": {"ohlcv_list": [[t0 + 60 * i, p, p, p, p, 1] for i, p in enumerate(px)]}}}
    M.gt = fake
    M.now = lambda: at(2026, 12, 29, 2, 0)          # the 28th is still running, so it must wait
    M.main()
    L = json.load(open(f"{d}/ledger.json"))
    assert L["nights"] == ["2026-12-26", "2026-12-27"] and len(L["trades"]) == 1, L
    assert seen == [int(at(2026, 12, 28, 6, 30).timestamp())]
    M.now = lambda: at(2026, 12, 29, 16, 0)         # hours late still reports, once
    M.main(); M.main()
    assert json.load(open(f"{d}/ledger.json"))["nights"][-1] == "2026-12-28"
    assert len(json.load(open(f"{d}/ledger.json"))["nights"]) == 3
    # no prices -> night stays open for the next run
    os.remove(f"{d}/ledger.json")
    def down(*a, **k): raise RuntimeError("down")
    M.gt = down
    try: M.main(); raise SystemExit("should have failed")
    except RuntimeError: pass
    assert json.load(open(f"{d}/ledger.json"))["nights"] == ["2026-12-26"]
print("OK")
