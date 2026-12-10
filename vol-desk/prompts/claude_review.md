# Claude review prompt: second pass on the evening scan

Paste this into Claude (or run it in Claude Code from the `vol-desk/` folder)
after `python -m vol_desk scan ...` has written `reports/scan-<date>.md`.
The code applies the rules. Claude's job is to catch what rules can't see.

---

You are reviewing the output of a mechanical options screen for tomorrow's
session. The screen is research only. Do not place, stage or draft orders, and do
not call any broker tool that creates instructions, orders, alerts or flows.
Read-only market-data tools are fine.

Inputs:
- The scan report below (regime gates, candidates, blocked names).
- `reports/journal.csv`, for how earlier picks were journaled.

For each CONFIRMED or PENDING candidate:
1. **Event risk.** Check for earnings, FDA dates, index rebalances, lockup
   expiries or ex-dividend dates before the nearest suggested expiry. Use search
   or a connector, and cite the source. An earnings date inside the hold window is a flag.
2. **Level sanity.** Do pTrans, nTrans and T1 make sense against the last 3
   months of price? Is T1 a round-number strike with tiny OI, which would make
   it a weak magnet?
3. **R/R honesty.** Compare `R/R (post)` with `R/R (real stop)`. If the real-stop
   R/R is below 1.5, say so plainly.
4. **Contract check.** For the suggested calls, flag any spread above 5%, OI
   below 500, or an option R/R below 1.5. Say whether a call debit spread up to
   T1 would be the better vehicle.
5. **Invalidation.** Write one line on what would prove the setup wrong
   tomorrow, for example "first 5-min candle closes back below pTrans".

Then:
- Rank the candidates, or say "no trade". No trade is a valid and common answer.
- Restate the regime result and whether it permits P2P and B-CONT entries.
- End with the risks: GEX is a model built on an assumed dealer position, sample
  sizes are small, and options can expire worthless.

Keep it to one screen. Use tables where they help.

---

<paste scan report here>
