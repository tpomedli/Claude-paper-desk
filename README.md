# Claude paper desk (free)

PAPER trading only. A free, automated version of the Overnight Desk rules (5-bot Solana/FOMO desk).

- **night** (10pm-6:05am CT): one long job. Every 15 minutes it finds new Solana pools on GeckoTerminal, keeps a
  waiting room, audits pools that are 10+ min old, and saves PAPER buy signals using only the data seen at that moment.
- **morning** (~6:05am CT, at the end of the night job): replays the night on 1-minute candles: dip entry, sizing, take
  profit, trailing stop, breakeven, stop loss, dead money. Writes `reports/<night>.md` and `reports/latest.md`, and
  updates `ledger.json`. A missed night is caught up by the next run, whatever time it starts.

GitHub starts scheduled jobs late and skips many, so `collect.yml` tries every hour. The first start that lands in the
window (or up to 3 hours before it) does the whole night; the others find nothing to do.

Any push to `desk/` runs a test (scan now + replay) into `data/test/` and `reports/test.md`; it never touches the real ledger.

Settings live in `desk/config.py` (same names as STEP 12 of the prompt).

Limits of the free data: no dev wallet, dev history, bundles, delegations or social checks; 1-minute candles
instead of 5-second polls; 1% fee + 1% slippage per side assumed. Data: [GeckoTerminal](https://www.geckoterminal.com) public API.
