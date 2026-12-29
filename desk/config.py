"""Claude paper desk settings. Same names and defaults as STEP 12 of the Overnight Desk prompt.
Only the settings the free data (GeckoTerminal) can support are used here."""

TZ = "America/Chicago"
NIGHT_START = "22:00"
NIGHT_END = "06:30"
LAST_BUY = "05:30"
REPORT_AT = "06:05"          # scans stop and the report is written
SCAN_EVERY_MIN = 15
START_EARLY_H = 3            # a job that starts this close to NIGHT_START waits for it

START_CASH = 1000.0          # paper_cash
FEE_PCT = 1.0                # per side, FOMO fee estimate
SLIPPAGE_PCT = 1.0           # paper_slippage_pct

# Scanner
MAX_AGE_H = 24
MIN_LIQUIDITY_USD = 15000
MIN_VOL_H1_USD = 10000
POOL_AGE_MIN = 10
ROOM_MAX = 30
LIQ_DROP_MAX_PCT = 50
NEW_POOL_PAGES = 3
TRENDING = [("5m", 2), ("1h", 1)]   # (duration, pages)
ANALYST_PER_RUN = 8

# Analyst
TOP10_MAX_PCT = 25
ALIVE_VOL_H1 = 25000
ORGANIC_BUYERS_H1 = 80
FLUSH_RATIO = 1.5
CHASE_H1_PCT = 200
PASS_SCORE = 70

# Brain
RISK_PER_TRADE_PCT = 3
STOP_PCT = 25
SIZE_LOSS_PCT = 45
FULL_SIZE_SCORE = 80
BELOW_FULL_PCT = 50
POOL_CAP_PCT = 2
MAX_TICKET_USD = 100
MIN_TICKET_USD = 2
MAX_TRADES_NIGHT = 5
NIGHT_LOSS_STOP_PCT = 10
COOLDOWN_AFTER_STOP_MIN = 20

# Executor
DIP_WAIT_MIN = 30
HIGH_WINDOW_MIN = 10
DIP_PCT = 15
CRASH_PCT = 35
RECHECK_PRICE_UP_PCT = 15
TP_MULTIPLE = 2.0
TP_SELL_PCT = 50
TRAIL_PCT = 40
TIGHT_TRAIL_AT = 4
TIGHT_TRAIL_PCT = 30

# Risk
BREAKEVEN_AT = 1.5
MAX_OPEN_POSITIONS = 3
DEAD_MONEY_H = 3
DEAD_MONEY_PCT = 5
NO_PRICE_MIN = 12            # minutes with no trade -> exit at last price
