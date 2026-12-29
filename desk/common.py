import json, os, time, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo
from . import config as C

TZ = ZoneInfo(C.TZ)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORCE = os.environ.get("FORCE") == "1"
TEST = os.environ.get("TEST") == "1"

# ---------- GeckoTerminal (free, 30 calls/min) ----------
BASE = "https://api.geckoterminal.com/api/v2"
_last = [0.0]
CALLS = [0]


def gt(path, params=None, tries=4, strict=False):
    """strict: raise when the data could not be fetched, instead of returning None (404 is still None)."""
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    for i in range(tries):
        wait = 2.2 - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        CALLS[0] += 1
        req = urllib.request.Request(url, headers={
            "accept": "application/json;version=20230302", "User-Agent": "claude-paper-desk/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code == 429 or e.code >= 500:
                time.sleep(10 * (i + 1))
                continue
            print("http", e.code, url)
            break
        except Exception as e:  # network blip
            print("net", type(e).__name__, url)
            time.sleep(5 * (i + 1))
    if strict:
        raise RuntimeError(f"no answer from GeckoTerminal: {url}")
    return None


# ---------- time ----------
def now():
    return datetime.now(TZ)


def hm(s):
    h, m = s.split(":")
    return dtime(int(h), int(m))


def in_night(t):
    s, e = hm(C.NIGHT_START), hm(C.NIGHT_END)
    return t.time() >= s or t.time() < e


def night_key(t):
    """A night is named by the local date it starts on."""
    d = t.date() if t.time() >= dtime(12, 0) else t.date() - timedelta(days=1)
    return d.isoformat()


def night_bounds(key):
    d = datetime.fromisoformat(key).date()
    start = datetime.combine(d, hm(C.NIGHT_START), TZ)
    end = datetime.combine(d + timedelta(days=1), hm(C.NIGHT_END), TZ)
    last_buy = datetime.combine(d + timedelta(days=1), hm(C.LAST_BUY), TZ)
    return start, end, last_buy


def parse_ts(s):
    if s is None:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


# ---------- files ----------
def path(*p):
    full = os.path.join(ROOT, *p)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    return full


def load(p, default):
    try:
        with open(path(p)) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(p, obj):
    with open(path(p), "w") as f:
        json.dump(obj, f, indent=1, default=str)


def fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))
