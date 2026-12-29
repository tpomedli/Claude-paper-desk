"""Executor + Brain + Risk replay. Runs at ~6:05am CT, or later: it replays every finished night that
has no report yet, oldest first. Takes the night's signals, pulls 1-minute candles from GeckoTerminal, and plays the desk's
dip entry, sizing and exit rules minute by minute. Writes reports/<night>.md/.json and ledger.json."""
import os, re
from datetime import datetime, timedelta, timezone
from . import config as C
from .common import gt, now, night_bounds, parse_ts, load, save, path, hm, ROOT, TZ, TEST, CALLS

COST = (C.FEE_PCT + C.SLIPPAGE_PCT) / 100


def candles(pool, end):
    r = gt(f"/networks/solana/pools/{pool}/ohlcv/minute",
           {"aggregate": 1, "limit": 1000, "currency": "usd", "token": "base",
            "before_timestamp": int(end.timestamp())}, strict=True)
    rows = (((r or {}).get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
    return sorted([(int(x[0]), float(x[1]), float(x[2]), float(x[3]), float(x[4])) for x in rows])


def find_entry(sig, cs, last_buy_ts):
    st = int(parse_ts(sig["ts"]).timestamp())
    for i, (ts, o, h, l, c) in enumerate(cs):
        if ts <= st:
            continue
        if ts > st + C.DIP_WAIT_MIN * 60 or ts > last_buy_ts:
            break
        hist = [x[4] for x in cs[:i + 1] if x[0] >= ts - C.HIGH_WINDOW_MIN * 60]
        high10 = max(hist)
        if c <= high10 * (1 - C.CRASH_PCT / 100):
            return None, f"crash {100 * (c / high10 - 1):.0f}%"
        if c <= high10 * (1 - C.DIP_PCT / 100):
            if sig.get("price") and c > sig["price"] * (1 + C.RECHECK_PRICE_UP_PCT / 100):
                return None, "ran before the click"
            return (ts, c), None
    return None, "no dip"


def play(entry_ts, entry_px, cs, end_ts):
    """Returns list of sells [(ts, frac, px, reason)], whether it is still open, and the fill price."""
    buy = entry_px * (1 + C.SLIPPAGE_PCT / 100)
    stop = buy * (1 - C.STOP_PCT / 100)
    peak, tp_done, left = buy, False, 1.0
    last_ts, last_c = entry_ts, entry_px
    sells = []
    for ts, o, h, l, c in cs:
        if ts <= entry_ts:
            continue
        if ts > end_ts:
            break
        if ts - last_ts >= C.NO_PRICE_MIN * 60:
            sells.append((last_ts + C.NO_PRICE_MIN * 60, left, last_c, "no price"))
            return sells, False, buy
        if l <= stop:
            px = o if o < stop else stop
            why = "trail" if tp_done else ("breakeven" if stop >= buy else f"stop -{C.STOP_PCT}%")
            sells.append((ts, left, px, why))
            return sells, False, buy
        if not tp_done and h >= buy * C.TP_MULTIPLE:
            frac = left * C.TP_SELL_PCT / 100
            sells.append((ts, frac, buy * C.TP_MULTIPLE, f"take profit {C.TP_MULTIPLE:g}x"))
            left -= frac
            tp_done = True
        if h >= buy * C.BREAKEVEN_AT:
            stop = max(stop, buy * (1 + 2 * COST))
        peak = max(peak, c)
        if tp_done:
            pct = C.TIGHT_TRAIL_PCT if peak >= buy * C.TIGHT_TRAIL_AT else C.TRAIL_PCT
            stop = max(stop, peak * (1 - pct / 100))
        if ts - entry_ts >= C.DEAD_MONEY_H * 3600 and c < buy * (1 + C.DEAD_MONEY_PCT / 100):
            sells.append((ts, left, c, "dead money"))
            return sells, False, buy
        last_ts, last_c = ts, c
    sells.append((last_ts, left, last_c, "still open (marked)"))
    return sells, True, buy


def ct(ts):
    return datetime.fromtimestamp(ts, timezone.utc).astimezone(TZ).strftime("%-I:%M%p").lower()


def simulate(signals, series, start_cash, last_buy_ts, end_ts):
    cands, skipped = [], []
    for s in signals:
        cs = series.get(s["pool"]) or []
        if not cs:
            skipped.append((s, "no candles"))
            continue
        e, why = find_entry(s, cs, last_buy_ts)
        if e:
            cands.append((e[0], e[1], s))
        else:
            skipped.append((s, why))
    cands.sort(key=lambda x: x[0])

    trades, streak, cool_until, half_rest = [], 0, 0, False
    for ets, epx, s in cands:
        closed = [t for t in trades if t["exit_ts"] <= ets]
        openp = [t for t in trades if t["exit_ts"] > ets]
        realized = sum(t["pnl"] for t in closed)
        if len(trades) >= C.MAX_TRADES_NIGHT:
            skipped.append((s, "max trades tonight")); continue
        if realized <= -start_cash * C.NIGHT_LOSS_STOP_PCT / 100:
            skipped.append((s, "night loss stop")); continue
        if len(openp) >= C.MAX_OPEN_POSITIONS:
            skipped.append((s, "gate: max open positions")); continue
        if ets < cool_until:
            skipped.append((s, "cooldown after stop")); continue
        free = start_cash + realized - sum(t["usd_in"] for t in openp)
        size = free * (C.RISK_PER_TRADE_PCT / 100) / (max(C.STOP_PCT, C.SIZE_LOSS_PCT) / 100)
        if s["score"] < C.FULL_SIZE_SCORE:
            size *= C.BELOW_FULL_PCT / 100
        if half_rest:
            size *= 0.5
        pool_cap = (s.get("liq") or 0) * C.POOL_CAP_PCT / 100
        cap = "pool" if pool_cap < min(size, C.MAX_TICKET_USD) else (
            "ticket" if size > C.MAX_TICKET_USD else "none")
        size = round(min(size, C.MAX_TICKET_USD, pool_cap, free), 2)
        if size < C.MIN_TICKET_USD:
            skipped.append((s, f"under ${C.MIN_TICKET_USD}")); continue
        sells, still, buy = play(ets, epx, series[s["pool"]], end_ts)
        tokens = size * (1 - C.FEE_PCT / 100) / buy
        proceeds = sum(tokens * f * px * (1 - COST) for _, f, px, _ in sells)
        exit_ts = max(x[0] for x in sells)
        pnl = proceeds - size
        last_reason = sells[-1][3]
        trades.append({"name": s["name"], "pool": s["pool"], "token": s["token"], "score": s["score"],
                       "signal": s["ts"], "entry_ts": ets, "entry": buy, "usd_in": size, "cap": cap,
                       "exit_ts": exit_ts, "exits": [[ct(a), round(f, 2), p, r] for a, f, p, r in sells],
                       "reason": last_reason, "pnl": round(pnl, 2), "pct": round(100 * pnl / size, 1),
                       "open": still, "mins": round((exit_ts - ets) / 60)})
        if last_reason.startswith("stop"):
            streak += 1
            cool_until = exit_ts + C.COOLDOWN_AFTER_STOP_MIN * 60
            if streak >= 2:
                half_rest = True
        elif not still:
            streak = 0
    return trades, skipped


def money(x):
    return f"{'+' if x >= 0 else '-'}${abs(x):,.2f}"


def band(score):
    return "80+" if score >= 80 else "70-79"


def report(key, trades, skipped, room, ledger, start_cash):
    pnl = round(sum(t["pnl"] for t in trades), 2)
    wins = sum(1 for t in trades if t["pnl"] > 0)
    st, reasons = {}, {}
    for v in room.values():
        st[v["status"]] = st.get(v["status"], 0) + 1
        if v["status"] in ("killed", "rejected") and v.get("reason"):
            r = v["reason"].split(":")[0] if v["status"] == "rejected" else v["reason"]
            r = "score below pass" if r.startswith("score") else r
            reasons[r] = reasons.get(r, 0) + 1
    allt = ledger["trades"]
    tot = round(sum(t["pnl"] for t in allt), 2)
    bands = {}
    for t in allt:
        b = bands.setdefault(band(t["score"]), {"n": 0, "wins": 0, "pnl": 0.0})
        b["n"] += 1; b["wins"] += t["pnl"] > 0; b["pnl"] = round(b["pnl"] + t["pnl"], 2)

    L = [f"# Claude paper desk · night of {key}", "",
         f"**Night P&L {money(pnl)} ({100 * pnl / start_cash:+.1f}%)** · "
         f"cash ${ledger['cash']:,.2f} · {len(trades)} trades, {wins} wins", ""]
    if trades:
        L += ["| Coin | Score | In | Size | Out | Net | Why |", "|---|---|---|---|---|---|---|"]
        for t in trades:
            L.append(f"| {t['name']} | {t['score']} | {ct(t['entry_ts'])} | ${t['usd_in']:.0f} | "
                     f"{t['exits'][-1][0]} | {t['pct']:+.1f}% ({money(t['pnl'])}) | {t['reason']} |")
        L.append("")
    if skipped:
        L += ["**Signals not bought**", ""]
        for s, why in skipped:
            L.append(f"- {s['name']} (score {s['score']}): {why}")
        L.append("")
    L += [f"**Scanner** · seen {len(room)} · " + " · ".join(f"{k} {v}" for k, v in sorted(st.items())), ""]
    if reasons:
        L.append("Kill/reject reasons: " + ", ".join(
            f"{k} {v}" for k, v in sorted(reasons.items(), key=lambda x: -x[1])))
        L.append("")
    L += [f"**Since start** · {len(ledger['nights'])} nights · {len(allt)} trades · "
          f"{(100 * sum(t['pnl'] > 0 for t in allt) / len(allt)) if allt else 0:.0f}% wins · "
          f"P&L {money(tot)} on ${C.START_CASH:,.0f}"]
    for b, v in sorted(bands.items()):
        L.append(f"- score {b}: {v['n']} trades, {100 * v['wins'] / v['n']:.0f}% wins, {money(v['pnl'])}")
    L += ["", "_PAPER only. Free GeckoTerminal data: dev wallet, dev history, bundles, delegations and social "
          "are not checked, and fills use 1-minute candles with 1% fee + 1% slippage per side._"]
    return "\n".join(L), {"night": key, "pnl": pnl, "cash": ledger["cash"], "trades": trades,
                          "skipped": [[s["name"], s["score"], w] for s, w in skipped], "scanner": st,
                          "reasons": reasons, "since_start": {"nights": len(ledger["nights"]),
                          "trades": len(allt), "pnl": tot, "bands": bands}}


def pending(t, done):
    """Finished nights with scan data and no ledger entry, oldest first."""
    out = []
    for key in sorted(os.listdir(os.path.join(ROOT, "data"))):
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", key) or key in done:
            continue
        ready = datetime.combine(datetime.fromisoformat(key).date() + timedelta(days=1), hm(C.REPORT_AT), TZ)
        if t >= ready:
            out.append(key)
    return out


def replay(key, ledger, end, last_buy):
    signals = load(f"data/{key}/signals.json", [])
    room = load(f"data/{key}/room.json", {})
    series = {s["pool"]: candles(s["pool"], end) for s in signals}
    start_cash = ledger["cash"]
    trades, skipped = simulate(signals, series, start_cash, int(last_buy.timestamp()), int(end.timestamp()))
    ledger["cash"] = round(start_cash + sum(x["pnl"] for x in trades), 2)
    ledger["trades"] += trades
    ledger["nights"].append(key)
    return report(key, trades, skipped, room, ledger, start_cash)


def main():
    t = now()
    fresh = {"start_cash": C.START_CASH, "cash": C.START_CASH, "trades": [], "nights": []}
    if TEST:
        md, js = replay("test", fresh, t, t)
        save("data/test/ledger.json", fresh)
        save("reports/test.json", js)
        with open(path("reports/test.md"), "w") as f:
            f.write(md)
        print(md, "\ncalls", CALLS[0])
        return
    ledger = load("ledger.json", fresh)
    todo = pending(t, set(ledger["nights"]))
    print("nights to report:", todo or "none")
    for key in todo:
        _, end, last_buy = night_bounds(key)
        md, js = replay(key, ledger, min(t, end), last_buy)   # raises if prices can't be fetched: retried next run
        save(f"reports/{key}.json", js)
        save("reports/latest.json", js)
        for name in (key, "latest"):
            with open(path(f"reports/{name}.md"), "w") as f:
                f.write(md)
        save("ledger.json", ledger)
        print(md, "\ncalls", CALLS[0])


if __name__ == "__main__":
    main()
