# Server checks and testnet cycle at d141ee5 (2026-11-08, owner-run, output pasted)

Server (Hetzner Helsinki) at d141ee5; pulled as root with /root/.ssh/live_trader_deploy
(core.sshCommand set). New unit installed + daemon-reload.

- `timedatectl`: System clock synchronized: yes (LT6-SEC-7, LT6-BN-2).
- Modes: /etc/live-trader 750 root:trader; env 640 root:trader; /opt/live-trader 755
  root:root; trader.py 644 root:root; `trader` = system user, /nonexistent, nologin
  (LT6-SEC-3, -4, -6). TRADER_HOME added to the env file (LT6-SEC-2, LT7-F-5).
- Manual start under the hardened unit, 13:24:00Z: `[testnet] flat; close 75980.01 <=
  SMA168 77314.61; equity 87000.00` (LT7-F-7: hardening does not break the step).
- `testnet-cycle` 13:24Z: buy FILLED 0.00013 BTC for 9.89301170 USDT (entry 76100.09);
  OCO take 83710.09 (+10%), stop 72295.09 (-5%), seen on Binance qty 0.00013;
  cancelled; sold 0.00013 FILLED; `CYCLE OK`. `status` after: open_orders [], no BTC,
  USDT 86999.99999870 (Fable condition 5, LT7-F-4 condition c).
- Note: testnet charged no BTC fee (sold qty = bought qty); live takes ~0.1%, handled by
  sizing the OCO from the free balance (LT6-BN fee check).

Not yet confirmed: owner received the `[testnet-cycle]` Telegram alert.
