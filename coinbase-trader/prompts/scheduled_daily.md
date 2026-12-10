# Draft: daily scheduled run (NOT created; needs Ryan's OK)

Schedule: daily at 00:15 UTC (4:15 PM Vancouver in winter, 5:15 PM in summer).
Environment: one that allows `api.coinbase.com` (and holds the key variables for `live`).

Prompt:

> In repo Chef1LL/The-Main-Repo, `cd coinbase-trader`. If `config.toml` is missing, copy `config.example.toml` to it. Restore `state/` from the
> `coinbase-trader-state` branch if it exists. Run `python -m coinbase_trader -c config.toml status`
> then `python -m coinbase_trader -c config.toml run`. Commit the updated `state/` to the
> `coinbase-trader-state` branch. Post a 3-line summary to the project thread: equity, what each coin's
> signal says, and any order placed or blocked. Do not change the config, the mode or the kill switch,
> and do not place orders any other way. If the run errors twice in a row, run `kill` and say why.
