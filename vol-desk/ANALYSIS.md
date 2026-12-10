# The "Claude finds options trades" Reddit post: what it says, what holds up

Sources read on 2026-12-10:

- [I have been using Claude to find highly actionable options trades](https://www.reddit.com/r/optionstrading/comments/1uk2nu2/i_have_been_using_claude_to_find_highly/) (r/optionstrading, u/rags2riches100, posted 2026-06-30, about 520 upvotes, about 90 comments)
- The same author's follow-up the next day, [Claude + Options Trading Update!](https://www.reddit.com/r/optionstrading/comments/1ukpdaw/claude_options_trading_update/) (about 120 upvotes)

## 1. What the system is

The author calls it **Vol Desk**: a mechanical swing-trading screen for single-stock
options built on **gamma exposure (GEX)** and **dealer positioning** data. Claude is
not discovering trades on its own. The author buys GEX data from two vendors
(GammaEdge and Tanuki Trades), saves it daily for about three months, and has Claude
apply a fixed rule set to that data each evening.

**Thesis.** When dealer delta positioning flips bullish on a name with strong options
structure, price tends to run toward the next large positive-gamma strike (+GEX).
You enter just above the "positive transition" level (pTrans) and target +GEX.

**Evening data.** There are two scans:

1. A *gamma screen* of 700+ names. For each name it records dealer delta balance,
   the prior session's delta, a grade out of 11 structural rules, open-interest
   depth, a Minervini momentum score, and the levels pTrans, nTrans, zeroGEX, +GEX,
   COTMP (center of put mass) and COTMC (center of call mass).
2. A *P2P scan* (pTrans to +GEX) of names whose spot price is already above pTrans,
   with R/R and cushion to target.

**Entry filters (all five must pass).**

| Filter | Rule |
|---|---|
| Grade | at least 9 of 11 rules. 8 or lower is a hard block |
| db_change | delta balance up at least 0.50 from the prior session. 0.30 for "grade 11 DEEP" names. Exempt if delta has been pegged at 1.00 for two sessions |
| COTMP cushion | spot at least 2% above the center of put mass. 1% for grade-11 DEEP or high db_change names |
| Spike-crash | blocked if +GEX sits on a prior spike high that was sold off |
| R/R | at least 2.0, measured as upside to +GEX against downside to pTrans |

**Trigger.** Enter on the first 5-minute candle that closes above pTrans after the
open, never on a pre-market price. Each name is labeled CONFIRMED, PENDING (within
0.5% below pTrans) or BLOCKED.

**Exits.** These four rules govern an open position:

1. Exit at the next open if a day closes below nTrans.
2. Exit if price is 10% below entry and also below pTrans.
3. Time stop: by day 7 the trade must have covered at least 50% of the distance to T1.
4. Stall stop: exit after 3 straight sessions that each gain less than 10% of the distance to T1.

At T1 (+GEX) you either bank the gain, or move the stop to entry and ride to T2.

**Regime gates.** All three are checked before new entries:

- SPY or QQQ up more than 0.5% on the session.
- More than 3 bullish names for every bearish name across the universe.
- Dealer delta on VIX is negative.

The mechanical P2P track can run with 2 of 3 gates on strong setups. A second
"B Continuation" track, for trending names with a Minervini score of at least 100,
needs all 3. HYG weakening while equities rise is a signal to size smaller.

**Claimed evidence.** "db_change ≥ 0.50 on entry → 100% win rate on closed trades"
and "spike-crash → 0/3", both from the first two weeks.

## 2. What is credible

- **The process is better than most retail setups.** The rules are written down,
  the stops are mechanical, the time and stall stops free up capital, there is a
  minimum R/R and a market-regime filter, and the T1/T2 rule stops a winner from
  turning into a loss. Those habits protect a trader whether or not GEX has any edge.
- **GEX is a real mechanism, with caveats.** Dealer hedging flows do affect
  short-term price behavior, mostly in index products and close to expiration.
  Ni, Pearson and Poteshman (2005), for example, found stocks clustering at option
  strikes on expiration dates. "Call walls" acting as magnets or resistance is a
  widely watched effect.
- **Using Claude as a rules engine plus narrator is sensible.** It is the part that
  is easy to copy. In this repo the rules run in code, which applies them the same
  way every time, and Claude reviews the output.

## 3. What is hype or unproven

1. **The sample is tiny.** "100% win rate" covers about two weeks of closed trades,
   and the count is never given. "0/3" is three trades. The thresholds (0.50, 2%,
   9/11, 2.0) look tuned on that same small sample, which is classic overfitting.
   Expect live results to be much worse.
2. **The market did the lifting.** The posts came during a strong rally, and one
   commenter said so directly: "everyone makes money on calls when green line goes
   up". A long-only call strategy tested only in an up-tape proves nothing yet.
3. **The R/R is flattering.** It measures risk to pTrans, but the real stops are
   nTrans or −10%. When the scan runs on demo data, a setup showing **2.6:1** by the
   post's definition is **1.1:1** against the real stop. Both numbers are in the report.
4. **Stock R/R is not option R/R.** The post never says which contracts it buys.
   Theta, IV changes and the bid/ask spread all come out of the move. The
   `contracts` module re-prices candidate calls at T1 and at the stop so you can see
   this.
5. **GEX rests on an assumption.** Every vendor assumes dealers are short the
   options customers hold. Covered calls, put writing and spreads break that
   assumption, and single-stock GEX is much noisier than index GEX. pTrans and nTrans
   are proprietary GammaEdge terms, so nobody outside can reproduce them exactly.
6. **The exit rules conflict.** Read literally, the 3-day stall stop exits most
   ordinary trades long before the day-7 time stop could apply.
7. **The trigger needs you at the screen.** Watching for a 5-minute close at
   9:35 ET clashes with the author's full-time job.
8. **The incentives are mixed.** The follow-up mentions a free group and "will
   eventually consider a paid one". The strategy write-up is pasted Claude output
   ("Sure. Here's the full picture…"), so some of the precision may be the model
   tidying up a looser process. No dated, pre-registered picks with outcomes have
   been published. When asked for picks, the author named RCAT, USAR and APP with
   no follow-up.

## 4. What the commenters said

- **"You're selling something."** This was the most common reaction ("Just drop the
  product link", "Reach out if you have any questions screams scam"). The author
  denied it, but the follow-up post floats a paid group later.
- **"What's the prompt?"** Repeated many times. The author answered by pasting the
  strategy summary above. One commenter posted their own generic "act as an
  institutional trader…" prompt.
- **Cherry-picking.** One user fed the screenshot to Claude, which called the
  numbers cherry-picked. Another asked for predictions before the fact instead of
  screenshots after it.
- **Wait for a full cycle.** "Update after a couple months then we'll see the
  true colors."
- **Supportive replies.** Some thanked the author for the detail, one said they had
  been doing something similar for months and were up 40%, and one is building a
  clone to sell.
- **Data source.** GammaEdge and Tanuki Trades (both paid).

## 5. Bottom line

Treat this as a disciplined *framework* with an **unproven edge**. The risk
management is worth adopting. The win-rate claim is not evidence of anything. The
recreation in this folder therefore puts its effort into three things the post lacks:

- an honest R/R, measured on both the underlying and the option,
- an append-only journal written before the session, so picks can't be cherry-picked later,
- a `score` command that forward-tests the journal against later prices.

Run it on paper for a few months, and include a down-market stretch, before you
size anything.

## 6. Post vs. this repo

| Post | Here | Fidelity |
|---|---|---|
| GammaEdge/Tanuki GEX levels | `gex.py` computes GEX from raw chains using the standard dealer-short model | Approximation. pTrans/nTrans are proprietary, see the docstring |
| Dealer delta balance and db_change | OI-weighted call delta minus put delta, scaled to −1..+1, compared with the stored prior session | Approximation |
| Grade out of 11 rules | `screen.grade()`, 11 rules covering call/put GEX ratios, OI depth and positioning | **Reconstructed**, because the post does not list the rules |
| 5 entry filters, CONFIRMED / PENDING / BLOCKED | `screen.evaluate()` | Faithful |
| Spike-crash block | `price_tools.spike_crash()` | Faithful to the description. Parameters reconstructed |
| Minervini score ≥ 100 | 7-point trend template scaled to 100 | Reconstructed scale |
| Regime gates, 2/3 vs 3/3 rule | `regime.py` | Faithful. The VIX and HYG inputs are supplied by you |
| 4 stops, T1/T2 lock | `exits.py` | Faithful |
| 5-minute trigger | Shown in the report. `score` approximates it with daily bars | Partial |
| "Filter through Claude" | `prompts/claude_review.md` | Equivalent role |
| (missing) option contract selection | `contracts.py` | Added |
| (missing) out-of-sample proof | `journal.csv` plus the `score` command | Added |
