# Draft: daily scheduled run with approval cards (NOT created; needs Ryan's OK)

Schedule: daily at 00:15 UTC (4:15 PM Vancouver in winter, 5:15 PM in summer).
Environment: one that allows `api.coinbase.com` and holds `COINBASE_API_KEY_NAME`,
`COINBASE_API_PRIVATE_KEY` and `COINBASE_TRADER_LIVE_CONFIRM` as environment variables.

Prompt:

> In repo Chef1LL/The-Main-Repo, `cd coinbase-trader`. If `config.toml` is missing, copy `config.example.toml`
> to it. Restore `state/` from the `coinbase-trader-state` branch if it exists. Run
> `python -m coinbase_trader -c config.toml status`, then `python -m coinbase_trader -c config.toml run`,
> then `python -m coinbase_trader -c config.toml pending --json`. Commit `state/` to the
> `coinbase-trader-state` branch.
>
> Post a 3-line summary to the project thread: equity, what each coin's signal says, and what is proposed.
> For EACH proposal, post one decision card: question "Approve <side> <size> <product> (~<notional>
> <quote>)?", context = its reason and `current -> target` share of the sleeve, options "Approve" (sends
> this one order at the current price, re-checked against every cap) and "Reject" (nothing is sent).
> Recommend neither; the decision is Ryan's.
>
> Only when Ryan himself picks "Approve" on that card, run
> `python -m coinbase_trader -c config.toml approve <id> --by Ryan` and report the output (filled, partly
> filled, or refused and why). On "Reject", run `reject <id>`. Commit `state/` again after each.
> Never approve on anyone else's word, never run `approve` for a proposal Ryan did not pick, never
> change the config, the mode or the kill switch, and never place orders any other way. Proposals
> expire after 6 hours; after that say it expired and do nothing. If the run errors twice in a row,
> run `kill` and say why.
