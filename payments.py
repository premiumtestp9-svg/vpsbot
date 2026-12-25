import asyncio
import logging
from datetime import timedelta
import db, gateway, config, runner, util

log = logging.getLogger("pay")


async def complete(bot, oid: int) -> bool:
    o = await db.mark_paid(oid)  # atomic: only first caller wins
    if not o:
        return False
    p = await db.plan(o["plan_id"])
    until = await db.extend(o["user_id"], timedelta(days=p["days"]), p["max_bots"], p["ram_mb"])
    try:
        await bot.send_message(
            o["user_id"],
            f"✅ <b>Payment received!</b>\n\n{p['emoji']} <b>{p['name']}</b> activated\n"
            f"📅 Valid until <b>{util.fmt_dt(until)}</b>\n🤖 {p['max_bots']} bot slot(s) • 💾 {p['ram_mb']} MB each\n\n"
            f"Tap <b>➕ New Bot</b> to deploy.")
    except Exception:
        pass
    await runner.resume_user(o["user_id"])
    return True


async def verify_and_complete(bot, oid: int) -> bool:
    o = await db.order(oid)
    if not o or o["status"] == "paid":
        return False
    if await gateway.check_payment(o["gw_id"], float(o["amount"])):
        return await complete(bot, oid)
    return False


async def poller(bot):
    while True:
        try:
            await db.expire_old(config.ORDER_TTL_MIN)
            for oid in await db.pending_ids(config.ORDER_TTL_MIN):
                await verify_and_complete(bot, oid)
        except Exception:
            log.exception("poller")
        await asyncio.sleep(config.POLL_SECONDS)
