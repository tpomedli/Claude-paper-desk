"""Scanner + Analyst. Runs every 15 min overnight (GitHub Actions).
Finds new Solana pools on GeckoTerminal, keeps a waiting room, audits the ones that are old enough,
and writes PAPER buy signals with the data as it stood at that moment (no look-ahead)."""
from . import config as C
from .common import gt, now, in_night, night_key, parse_ts, load, save, fnum, clamp, FORCE, TEST, CALLS

SKIP_TOKENS = {
    "So11111111111111111111111111111111111111112",   # wSOL
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
}


def parse_pool(item):
    a = item.get("attributes", {})
    rel = item.get("relationships", {})
    bid = (rel.get("base_token", {}).get("data") or {}).get("id", "")
    tx, vol, pc = a.get("transactions") or {}, a.get("volume_usd") or {}, a.get("price_change_percentage") or {}
    m5, h1 = tx.get("m5") or {}, tx.get("h1") or {}
    return {
        "pool": a.get("address"),
        "token": bid.split("_", 1)[1] if "_" in bid else None,
        "name": a.get("name"),
        "dex": (rel.get("dex", {}).get("data") or {}).get("id"),
        "created": a.get("pool_created_at"),
        "price": fnum(a.get("base_token_price_usd")),
        "liq": fnum(a.get("reserve_in_usd")),
        "fdv": fnum(a.get("fdv_usd")),
        "vol_m5": fnum(vol.get("m5")), "vol_h1": fnum(vol.get("h1")),
        "pc_m5": fnum(pc.get("m5")), "pc_h1": fnum(pc.get("h1")),
        "buys_m5": m5.get("buys"), "sells_m5": m5.get("sells"),
        "buyers_m5": m5.get("buyers"), "sellers_m5": m5.get("sellers"),
        "buyers_h1": h1.get("buyers"), "sellers_h1": h1.get("sellers"),
    }


def age_min(p, t):
    c = parse_ts(p.get("created"))
    return (t - c).total_seconds() / 60 if c else None


def discover():
    found = []
    for page in range(1, C.NEW_POOL_PAGES + 1):
        r = gt("/networks/solana/new_pools", {"page": page, "include": "base_token"})
        found += (r or {}).get("data", [])
    for dur, pages in C.TRENDING:
        for page in range(1, pages + 1):
            r = gt("/networks/solana/trending_pools", {"page": page, "duration": dur})
            found += (r or {}).get("data", [])
    return [parse_pool(x) for x in found]


def refresh(addrs):
    out = {}
    for i in range(0, len(addrs), 30):
        r = gt("/networks/solana/pools/multi/" + ",".join(addrs[i:i + 30]))
        for x in (r or {}).get("data", []):
            p = parse_pool(x)
            out[p["pool"]] = p
    return out


def revoked(v):
    return v is None or str(v).strip().lower() in ("", "no", "none", "null", "false", "revoked")


def analyst(p, first):
    """8 layers; layers the free data can't see are n/a (not counted as red in PAPER)."""
    info = ((gt(f"/networks/solana/tokens/{p['token']}/info") or {}).get("data") or {}).get("attributes") or {}
    L = []
    if "mint_authority" in info or "freeze_authority" in info:
        ok = revoked(info.get("mint_authority")) and revoked(info.get("freeze_authority"))
        L.append([1, "Authorities", ok, "Revoked" if ok else "authority live"])
    else:
        L.append([1, "Authorities", None, "no data"])
    L.append([2, "Dev wallet", None, "n/a (free data)"])
    L.append([3, "Dev history", None, "n/a (free data)"])
    top10 = fnum(((info.get("holders") or {}).get("distribution_percentage") or {}).get("top_10"))
    L.append([4, "Top 10", None if top10 is None else top10 < C.TOP10_MAX_PCT,
              "no data" if top10 is None else f"{top10:.1f}%"])
    liq = p.get("liq") or 0
    drop = 100 * (1 - liq / first["liq_max"]) if first.get("liq_max") else 0
    L.append([5, "Liquidity", drop <= C.LIQ_DROP_MAX_PCT, f"${liq:,.0f} ({-drop:+.0f}% vs peak)"])
    L.append([6, "Pool age", True, f"{age_min(p, now()) or 0:.0f}m"])
    hp = info.get("is_honeypot")
    L.append([7, "Honeypot", None if hp in (None, "unknown") else not (hp is True or str(hp).lower() == "yes"),
              str(hp)])
    L.append([8, "Delegations", None, "n/a (free data)"])

    b1, s1 = p.get("buyers_h1") or 0, p.get("sellers_h1") or 0
    b5, s5 = p.get("buyers_m5") or 0, p.get("sellers_m5") or 0
    alive = clamp((p.get("vol_h1") or 0) / C.ALIVE_VOL_H1)
    organic = clamp(b1 / C.ORGANIC_BUYERS_H1)
    if s1 > b1:
        organic *= 0.5
    flush = 1.0 if s5 <= b5 else (0.5 if s5 <= C.FLUSH_RATIO * max(b5, 1) else 0.0)
    chase = clamp((p.get("pc_h1") or 0) / C.CHASE_H1_PCT)
    score = round(100 * (alive + organic + flush + (1 - chase)) / 4)
    red = next((l for l in L if l[2] is False), None)
    return {"layers": L, "score": score, "parts": dict(alive=round(alive, 2), organic=round(organic, 2),
            flush=flush, chase=round(chase, 2), gt_score=info.get("gt_score")),
            "red": f"{red[1]}: {red[3]}" if red else None}


def main():
    t = now()
    if not (in_night(t) or FORCE):
        print("outside night window", t)
        return
    key = "test" if TEST else night_key(t)
    room = load(f"data/{key}/room.json", {})
    signals = load(f"data/{key}/signals.json", [])
    signalled = {s["pool"] for s in signals}

    # 1. discover
    for p in discover():
        if not p["pool"] or not p["token"] or p["token"] in SKIP_TOKENS or p["pool"] in room:
            continue
        a = age_min(p, t)
        if a is None or a > C.MAX_AGE_H * 60:
            continue
        room[p["pool"]] = {"first_seen": t.isoformat(), "status": "waiting", "reason": None,
                           "liq_max": p["liq"] or 0, "snap": p}

    # 2. refresh waiting pools that the discovery snapshot didn't just update
    waiting = [k for k, v in room.items() if v["status"] == "waiting"]
    fresh = refresh([k for k in waiting if room[k]["first_seen"] != t.isoformat()])
    for k, p in fresh.items():
        if k in room:
            room[k]["snap"] = p
            room[k]["liq_max"] = max(room[k]["liq_max"], p["liq"] or 0)

    # 3. scanner rules
    ready = []
    for k in waiting:
        r, p = room[k], room[k]["snap"]
        a = age_min(p, t) or 0
        liq, v1 = p.get("liq") or 0, p.get("vol_h1") or 0
        if r["liq_max"] and liq < r["liq_max"] * (1 - C.LIQ_DROP_MAX_PCT / 100) and r["liq_max"] >= C.MIN_LIQUIDITY_USD:
            r.update(status="killed", reason="liquidity dropping")
        elif a > C.MAX_AGE_H * 60:
            r.update(status="killed", reason="aged out")
        elif a >= C.POOL_AGE_MIN and liq >= C.MIN_LIQUIDITY_USD and v1 >= C.MIN_VOL_H1_USD:
            ready.append(k)
        elif a > 180:  # 3h in the room without meeting the bar
            r.update(status="killed", reason="never met liquidity/volume")
    # room cap: keep the most active
    still = sorted([k for k in waiting if room[k]["status"] == "waiting" and k not in ready],
                   key=lambda k: room[k]["snap"].get("vol_h1") or 0, reverse=True)
    for k in still[C.ROOM_MAX:]:
        room[k].update(status="killed", reason="room full")

    # 4. analyst (most volume first)
    ready.sort(key=lambda k: room[k]["snap"].get("vol_h1") or 0, reverse=True)
    for k in ready[:C.ANALYST_PER_RUN]:
        r, p = room[k], room[k]["snap"]
        res = analyst(p, r)
        r["audit"] = res
        if res["red"]:
            r.update(status="rejected", reason=res["red"])
        elif res["score"] < C.PASS_SCORE:
            r.update(status="rejected", reason=f"score {res['score']} < {C.PASS_SCORE}")
        else:
            r.update(status="passed", reason=None)
            if k not in signalled:
                signals.append({"ts": t.isoformat(), "pool": k, "token": p["token"], "name": p["name"],
                                "price": p["price"], "liq": p["liq"], "vol_h1": p["vol_h1"],
                                "score": res["score"], "parts": res["parts"], "layers": res["layers"]})

    save(f"data/{key}/room.json", room)
    save(f"data/{key}/signals.json", signals)
    st = {}
    for v in room.values():
        st[v["status"]] = st.get(v["status"], 0) + 1
    print(t.isoformat(), "calls", CALLS[0], "room", st, "signals", len(signals))


if __name__ == "__main__":
    main()
