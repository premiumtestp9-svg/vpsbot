import asyncpg
from datetime import timedelta
import config

pool: asyncpg.Pool = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id BIGINT PRIMARY KEY, name TEXT, username TEXT, joined TIMESTAMPTZ DEFAULT now(),
  sub_until TIMESTAMPTZ, max_bots INT DEFAULT 0, ram_mb INT DEFAULT 256);
CREATE TABLE IF NOT EXISTS plans(
  id SERIAL PRIMARY KEY, name TEXT NOT NULL, price NUMERIC(10,2) NOT NULL, days INT NOT NULL,
  max_bots INT NOT NULL, ram_mb INT NOT NULL, emoji TEXT DEFAULT '🚀', active BOOLEAN DEFAULT TRUE);
CREATE TABLE IF NOT EXISTS orders(
  id SERIAL PRIMARY KEY, user_id BIGINT, plan_id INT REFERENCES plans(id), amount NUMERIC(10,2),
  status TEXT DEFAULT 'pending', pay_url TEXT, created_at TIMESTAMPTZ DEFAULT now(), paid_at TIMESTAMPTZ);
CREATE TABLE IF NOT EXISTS bots(
  id SERIAL PRIMARY KEY, user_id BIGINT, name TEXT, entry TEXT, status TEXT DEFAULT 'stopped',
  desired TEXT DEFAULT 'stopped', created_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS bot_env(
  bot_id INT REFERENCES bots(id) ON DELETE CASCADE, k TEXT, v TEXT, PRIMARY KEY(bot_id,k));
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS gw_id TEXT;
"""


async def init():
    global pool
    pool = await asyncpg.create_pool(config.DATABASE_URL, min_size=1, max_size=8)
    await pool.execute(SCHEMA)


# ---- users / subscription
async def upsert_user(u):
    await pool.execute(
        "INSERT INTO users(id,name,username) VALUES($1,$2,$3) "
        "ON CONFLICT (id) DO UPDATE SET name=$2, username=$3", u.id, u.full_name, u.username)


async def user(uid):
    return await pool.fetchrow("SELECT * FROM users WHERE id=$1", uid)


async def all_user_ids():
    return [r["id"] for r in await pool.fetch("SELECT id FROM users")]


async def extend(uid, delta: timedelta, max_bots, ram_mb):
    await pool.execute("INSERT INTO users(id) VALUES($1) ON CONFLICT DO NOTHING", uid)
    return await pool.fetchval(
        "UPDATE users SET "
        "max_bots = CASE WHEN sub_until IS NOT NULL AND sub_until>now() THEN GREATEST(max_bots,$3) ELSE $3 END,"
        "ram_mb = CASE WHEN sub_until IS NOT NULL AND sub_until>now() THEN GREATEST(ram_mb,$4) ELSE $4 END,"
        "sub_until = GREATEST(coalesce(sub_until, now()), now()) + $2 "
        "WHERE id=$1 RETURNING sub_until", uid, delta, max_bots, ram_mb)


async def revoke(uid):
    await pool.execute("UPDATE users SET sub_until=now() WHERE id=$1", uid)


# ---- plans
async def plans_active():
    return await pool.fetch("SELECT * FROM plans WHERE active ORDER BY price")


async def plans_all():
    return await pool.fetch("SELECT * FROM plans ORDER BY id")


async def plan(pid):
    return await pool.fetchrow("SELECT * FROM plans WHERE id=$1", pid)


async def add_plan(name, price, days, bots, ram, emoji):
    return await pool.fetchval(
        "INSERT INTO plans(name,price,days,max_bots,ram_mb,emoji) VALUES($1,$2,$3,$4,$5,$6) RETURNING id",
        name, price, days, bots, ram, emoji)


async def disable_plan(pid):
    await pool.execute("UPDATE plans SET active=FALSE WHERE id=$1", pid)


# ---- orders
async def create_order(uid, pid, amount):
    return await pool.fetchval("INSERT INTO orders(user_id,plan_id,amount) VALUES($1,$2,$3) RETURNING id", uid, pid, amount)


async def set_gateway(oid, gw_id, url):
    await pool.execute("UPDATE orders SET gw_id=$2, pay_url=$3 WHERE id=$1", oid, gw_id, url)


async def order_by_gw(gw_id):
    return await pool.fetchrow("SELECT * FROM orders WHERE gw_id=$1", gw_id)


async def order(oid):
    return await pool.fetchrow("SELECT * FROM orders WHERE id=$1", oid)


async def mark_paid(oid):
    return await pool.fetchrow(
        "UPDATE orders SET status='paid', paid_at=now() WHERE id=$1 AND status IN ('pending','expired','cancelled') RETURNING *", oid)


async def cancel_order(oid, uid):
    return await pool.fetchval(
        "UPDATE orders SET status='cancelled' WHERE id=$1 AND user_id=$2 AND status='pending' RETURNING id", oid, uid)


async def pending_ids(ttl):
    rows = await pool.fetch(
        "SELECT id FROM orders WHERE status='pending' AND created_at > now()-make_interval(mins=>$1)", ttl)
    return [r["id"] for r in rows]


async def expire_old(ttl):
    await pool.execute(
        "UPDATE orders SET status='expired' WHERE status='pending' AND created_at <= now()-make_interval(mins=>$1)", ttl)


# ---- bots
async def create_bot(uid, name):
    return await pool.fetchval("INSERT INTO bots(user_id,name) VALUES($1,$2) RETURNING id", uid, name)


async def bot(bid):
    return await pool.fetchrow("SELECT * FROM bots WHERE id=$1", bid)


async def user_bots(uid):
    return await pool.fetch("SELECT * FROM bots WHERE user_id=$1 ORDER BY id", uid)


async def count_bots(uid):
    return await pool.fetchval("SELECT count(*) FROM bots WHERE user_id=$1", uid)


async def set_status(bid, status, desired=None):
    await pool.execute("UPDATE bots SET status=$2, desired=coalesce($3,desired) WHERE id=$1", bid, status, desired)


async def set_entry(bid, entry):
    await pool.execute("UPDATE bots SET entry=$2 WHERE id=$1", bid, entry)


async def delete_bot(bid):
    await pool.execute("DELETE FROM bots WHERE id=$1", bid)


async def restore_list():
    return await pool.fetch(
        "SELECT b.id FROM bots b JOIN users u ON u.id=b.user_id "
        "WHERE b.desired='running' AND u.sub_until>now() AND b.entry IS NOT NULL")


async def expired_running():
    return await pool.fetch(
        "SELECT b.id,b.user_id,b.name FROM bots b JOIN users u ON u.id=b.user_id "
        "WHERE b.desired='running' AND b.status<>'suspended' AND (u.sub_until IS NULL OR u.sub_until<=now())")


async def suspended_of(uid):
    return await pool.fetch("SELECT id FROM bots WHERE user_id=$1 AND desired='running' AND status='suspended'", uid)


async def user_bot_ids(uid):
    return [r["id"] for r in await pool.fetch("SELECT id FROM bots WHERE user_id=$1", uid)]


# ---- settings
async def get_setting(k):
    return await pool.fetchval("SELECT v FROM settings WHERE k=$1", k)


async def set_setting(k, v):
    await pool.execute("INSERT INTO settings(k,v) VALUES($1,$2) ON CONFLICT (k) DO UPDATE SET v=$2", k, v)


async def del_setting(k):
    await pool.execute("DELETE FROM settings WHERE k=$1", k)


# ---- env
async def set_env(bid, k, v):
    await pool.execute("INSERT INTO bot_env(bot_id,k,v) VALUES($1,$2,$3) ON CONFLICT (bot_id,k) DO UPDATE SET v=$3", bid, k, v)


async def del_env(bid, k):
    return await pool.fetchval("DELETE FROM bot_env WHERE bot_id=$1 AND k=$2 RETURNING k", bid, k)


async def get_env(bid):
    return {r["k"]: r["v"] for r in await pool.fetch("SELECT k,v FROM bot_env WHERE bot_id=$1", bid)}


async def stats():
    return await pool.fetchrow(
        "SELECT (SELECT count(*) FROM users) AS users,"
        "(SELECT count(*) FROM users WHERE sub_until>now()) AS active_users,"
        "(SELECT count(*) FROM bots) AS bots,"
        "(SELECT count(*) FROM bots WHERE status='running') AS running,"
        "(SELECT coalesce(sum(amount),0) FROM orders WHERE status='paid') AS revenue")
