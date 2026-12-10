# Draft: weekday scheduled Claude session for Alpaca paper trading

Not created yet. It is created only after Ryan approves it, and only once the cloud
environment allows `paper-api.alpaca.markets` and `data.alpaca.markets` and holds the
`APCA_API_KEY_ID` / `APCA_API_SECRET_KEY` secrets for an Alpaca **paper** account.

**Schedule:** Monday to Friday at 10:15, 12:30 and 15:15 America/Toronto (ET), a new
session each time. Cron: `15 10 * * 1-5`, `30 12 * * 1-5`, `15 15 * * 1-5` with
`CRON_TZ=America/Toronto`.

**Prompt:**

> Run one cycle of the spy-trader bot against Alpaca paper trading. This is a paper
> account; do not change the mode, the live settings or any risk limit, and never set
> SPY_TRADER_LIVE_CONFIRM.
>
> 1. In Chef1LL/The-Main-Repo, `cd spy-trader`. Restore `state/` from the branch
>    `spy-trader-state` if it exists (it holds state.json and journal.jsonl).
> 2. Read the VIX from the Questrade connector (`get_quotes` for `VIX.IN`).
> 3. Run `python -m spy_trader --config config.alpaca-paper.toml run --vix <VIX>` where
>    that config is `config.example.toml` with `mode = "alpaca-paper"`.
> 4. Commit `state/` back to `spy-trader-state` and push.
> 5. If the run printed OPEN, CLOSE, a fill, a rejection, a daily-limit halt or an error,
>    post a two-line summary to the project thread. Otherwise post nothing.
> 6. If the command fails three runs in a row (see the journal), run
>    `python -m spy_trader --config config.alpaca-paper.toml kill --reason "scheduled run errors"`
>    and report it.
