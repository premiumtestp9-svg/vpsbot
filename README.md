# Bot Hosting Platform (Railway)

Users buy a plan (UPI auto-verify) → upload `.py`/`.zip` + `requirements.txt` → bot runs 24/7.
Owner can grant free time: `/grant <user_id> 3d` / `12h` / `1d12h`.

## Deploy
1. Use a **separate Railway project** for this (it runs strangers' code — keep no other secrets there).
2. Add **PostgreSQL** plugin + a **Volume mounted at `/data`** (uploads + installed deps live there).
3. Variables: `BOT_TOKEN`, `ADMIN_IDS`, `BRAND_NAME`, `SUPPORT_USERNAME`, `DATA_DIR=/data`.
4. Networking → Generate Domain. Gateway callback: `https://<domain>/webhook/gateway`.
5. Edit `create_payment()` / `check_payment()` in `gateway.py` for your UPI provider (empty `GATEWAY_URL` = test mode).
6. In Telegram: `/admin` → `/addplan Starter | 99 | 30 | 1 | 256 | 🚀`.

## Isolation (what it does / doesn't)
Each bot: own Linux uid (when container is root), private 0700 dir, scrubbed env (no tokens/DB URL),
RAM / process / file-size limits, crash-loop stop, auto-pause on expiry, auto-resume on renewal.
Not a full sandbox: network is open and CPU is shared. Keep plans small; for hard isolation use Docker-per-bot on a VPS.
