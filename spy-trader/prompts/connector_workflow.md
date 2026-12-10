# Using the bot with the Questrade connector (no API token)

Paste this into a Claude session that has the Questrade connector, from the `spy-trader` folder.

---

1. Call `get_quotes` for `SPY` and `VIX.IN`. Note SPY's mid and VIX's last price.
2. Call `get_option_expiries` for SPY (securityUuid from `search_symbols`). Pick every expiry
   between 30 and 45 days out.
3. For each such expiry call `get_option_chain` with `symbol: SPY`, `optionType: Put`,
   `fromExpiryDate` = `toExpiryDate` = that expiry, `strikeRange` from 80% to 100% of spot,
   `includeQuotes: true`, `includeGreeks: true`, following `nextOffset` until `hasMore` is false.
4. Save `{"underlying": "SPY", "asof": <now, ISO UTC>, "spot": <SPY mid>, "pages": [<every page>]}`
   to `state/chain.json`.
5. Run `python -m spy_trader --config config.toml run --chain-file state/chain.json --vix <VIX>`
   and show me its output.
6. If it wrote a ticket to `state/approval_queue/`, show me the ticket. **Do not place any order
   unless I say so in this chat.** If I approve, place leg 1 with `create_option_instruction`
   (operation `create`, the leg's `optionContractId`, side, qty, `type: limit`, `limitPrice`),
   wait until `get_instruction` shows it filled, then place leg 2 the same way. Every order is a
   push notification I approve on my phone.
7. When both legs fill, run `python -m spy_trader --config config.toml confirm <ticket_id> --price <net>`.

---

Chain-file runs skip the quote-age check, so run the bot right after fetching the chain.
