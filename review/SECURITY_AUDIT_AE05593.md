# Security audit of ae05593 (final pre-live check, 2026-11-08)

Reviewer: Claude Opus 5.5 (claude-opus-5-5), agent-skills:security-auditor subagent.
Read-only; no credentials used. Not checked: the live server itself (file modes,
users, deploy key, systemd version), Binance symbol-whitelist feature.

Verified sound: HMAC signs the exact sent query/body (trader.py:91-103),
timestamp ms, recvWindow 5000 (official request-security page, fetched 2026-11-08);
default TLS verification; no secret in Binance errors (115), transport errors (118),
crash alert (606), state or logs; Telegram plain text (no markup injection).

## Findings

- **LT6-SEC-1 NON-BLOCKING** trader.py:568-572. A control character in the Telegram
  token makes urlopen raise `http.client.InvalidURL` (not OSError) whose message holds
  the URL with the token; it escapes `send` and the traceback reaches journald.
  Fix: catch `Exception` in `send`, print type only.
- **LT6-SEC-2 NON-BLOCKING/QUESTION** README.md:28-29, trader.py:615. `TRADER_HOME`
  is only in the unit; owner commands run by hand use `/opt/live-trader/state`
  (wrong file; fails safe but confusing). Loading env via argv exposes secrets in /proc.
  Fix: add `TRADER_HOME=/var/lib/live-trader` to the env file, or document one
  systemd-run command.
- **LT6-SEC-3 NON-BLOCKING** design. The `trader` uid can read the key and trade
  from the whitelisted IP; loss capped by the dedicated ~$50 account (no withdrawals).
  Fix: no-login system user, root-owned /opt/live-trader (0755/0644).
- **LT6-SEC-4 NON-BLOCKING** server. Env file root:trader 0640 acceptable,
  root:root 0600 slightly better; never world-readable; aqt-paper not in group trader.
- **LT6-SEC-5 NON-BLOCKING** deploy/live-trader.service. Cheap hardening safe for
  stdlib urllib (PrivateDevices, Protect*, RestrictAddressFamilies=AF_INET AF_INET6
  AF_UNIX, CapabilityBoundingSet=, MemoryDenyWriteExecute, SystemCallFilter=@system-service,
  UMask=0077) and `TimeoutStartSec=15min` (oneshot has no start timeout; DNS is not
  covered by urlopen's timeout, so a hung step would hold the lock).
- **LT6-SEC-6 QUESTION** deploy. Deploy key read-only, held by root not trader;
  check `git log -1` equals the reviewed commit.
- **LT6-SEC-7 NON-BLOCKING** server. Clock must be synced (`timedatectl`), else
  -1021 rejections (fail safe, but no trading).
- **LT6-SEC-8 QUESTION** trader.py:114 vs README.md:20. README says 429 stays
  pending; code treats 4xx incl. 429 as a definite rejection. Binance says
  rate-limited requests are not executed, so the README wording should change.

Live-key checklist (verified on Binance FAQ: trading on a system HMAC key needs an
IP restriction): dedicated sub-account, new key, Reading + Spot trading only, no
withdrawals/margin/futures/transfer, server IPv4 only, BTCUSDT symbol whitelist if
offered (not verified), key only in the env file, delete testnet keys, 2FA.

Verdict: **GO WITH CONDITIONS** (env not world-readable, trader no-login and code
root-owned, key per checklist, clock synced).

Adjudication: see ADJUDICATION_AE05593.md.
