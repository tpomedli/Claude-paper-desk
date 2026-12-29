"""One long overnight job. GitHub starts scheduled jobs late and skips many of them, so whichever
start gets through stays on: it scans every SCAN_EVERY_MIN minutes, then writes the morning report.
A job can last 6 hours at most, so before that it asks the workflow to start the next one."""
import os, subprocess, sys, time
from datetime import datetime, timedelta
from . import config as C
from .common import now, hm, TZ

MAX_RUN = timedelta(hours=5, minutes=30)


def window(t):
    """(scan start, report time) of the night in progress at t, or the next one."""
    rep = datetime.combine(t.date(), hm(C.REPORT_AT), TZ)
    if t >= rep:
        rep += timedelta(days=1)
    start = datetime.combine(rep.date() - timedelta(days=1), hm(C.NIGHT_START), TZ)
    return start, rep


def run(*cmd):
    print("+", *cmd, flush=True)
    return subprocess.run(cmd).returncode


def commit(label):
    run("git", "add", "-A", "data", "reports")
    if os.path.exists("ledger.json"):
        run("git", "add", "ledger.json")
    if subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode == 0:
        return True
    run("git", "commit", "-q", "-m", f"{label} {now():%Y-%m-%d %H:%M} CT")
    for _ in range(4):
        if run("git", "pull", "--rebase", "-q") == 0 and run("git", "push", "-q") == 0:
            return True
        subprocess.run(["git", "rebase", "--abort"], stderr=subprocess.DEVNULL)
        time.sleep(5)
    print("::warning::could not push", label)
    return False


def output(k, v):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"{k}={v}\n")


def sleep_until(t):
    time.sleep(max(0, (t - now()).total_seconds()))


def main():
    began = now()
    start, rep = window(began)
    code = run(sys.executable, "-m", "desk.morning")      # catch up any missed report first
    ok = commit("morning")
    if began < start - timedelta(hours=C.START_EARLY_H):
        print("not near tonight's window", began)
        sys.exit(code or (0 if ok else 1))
    sleep_until(start)
    while now() < rep and now() - began < MAX_RUN:
        tick = now()
        if run(sys.executable, "-m", "desk.collect"):
            print("::warning::scan failed, trying again next round")
        commit("collect")
        sleep_until(min(tick + timedelta(minutes=C.SCAN_EVERY_MIN), rep))
    if now() < rep:
        output("handoff", "1")
        return
    code = run(sys.executable, "-m", "desk.morning")
    ok = commit("morning")
    sys.exit(code or (0 if ok else 1))


if __name__ == "__main__":
    main()
