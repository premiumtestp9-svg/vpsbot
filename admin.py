import asyncio
import html
import re
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton as B, InlineKeyboardMarkup as M
import db, config, runner, util, gateway
from util import money

router = Router()
router.message.filter(lambda m: m.from_user and m.from_user.id in config.ADMIN_IDS)
router.callback_query.filter(lambda c: c.from_user.id in config.ADMIN_IDS)


class SetKey(StatesGroup):
    key = State()

HELP = ("🛠 <b>Owner panel</b>\n\n"
        "/stats\n/plans_admin\n"
        "/addplan <code>Name | price | days | bots | ram_mb | emoji</code>\n"
        "/delplan <code>id</code>\n\n"
        "🎁 <b>Free access</b>\n"
        "/grant <code>user_id 3d</code> — also <code>12h</code>, <code>1d12h</code>\n"
        "/grant <code>user_id 2d 3 512</code> — with 3 bots, 512 MB\n"
        "/revoke <code>user_id</code> — end access now\n\n"
        "/user <code>user_id</code> — account info\n"
        "/killbot <code>bot_id</code>\n/broadcast <code>text</code>\n\n"
        "💳 <b>Gateway</b>\n/setkey <code>fam_xxx</code>\n/delkey")


def args(m: Message):
    p = m.text.split(maxsplit=1)
    return p[1] if len(p) > 1 else ""


def panel_kb():
    return M(inline_keyboard=[
        [B(text="🔑 Set FamPay API Key", callback_data="adm:setkey", style="success")],
        [B(text="🗑 Remove Key", callback_data="adm:delkey", style="danger")]])


@router.message(Command("admin"))
async def admin(m: Message):
    key = await gateway.api_key()
    status = f"✅ key saved (…{html.escape(key[-4:])})" if key else "❌ not set, buying is off"
    await m.answer(f"{HELP}\n\nStatus: {status}", reply_markup=panel_kb())


async def save_key(m: Message, key: str):
    try:
        await m.delete()  # keep the key out of chat history
    except Exception:
        pass
    if not re.fullmatch(r"fam_[A-Za-z0-9_-]{8,100}", key):
        return await m.answer("❌ That is not an API key. It starts with <code>fam_</code>. Send /admin to retry.")
    ok = await gateway.test_key(key)
    if ok is False:
        return await m.answer("❌ FamGateway rejected this key. Nothing saved.")
    await db.set_setting(gateway.KEY_NAME, key)
    await m.answer("✅ Key verified and saved." if ok else
                   "⚠️ Key saved, but FamGateway could not be reached to check it. Test with a ₹1 plan.")


@router.callback_query(F.data == "adm:setkey")
async def ask_key(c: CallbackQuery, state: FSMContext):
    await state.set_state(SetKey.key)
    await c.message.answer("🔑 Send your FamGateway <b>API key</b> (<code>fam_…</code>) now.\n"
                           "<i>Your message is deleted right after.</i>")
    await c.answer()


@router.callback_query(F.data == "adm:delkey")
async def del_key_btn(c: CallbackQuery):
    await db.del_setting(gateway.KEY_NAME)
    await c.answer("Key removed. Buying is off.", show_alert=True)


@router.message(SetKey.key, F.text, ~F.text.startswith("/"))
async def got_key(m: Message, state: FSMContext):
    await state.clear()
    await save_key(m, m.text.strip())


@router.message(Command("setkey"))
async def setkey(m: Message, state: FSMContext):
    await state.clear()
    await save_key(m, args(m).strip())


@router.message(Command("delkey"))
async def delkey(m: Message):
    await db.del_setting(gateway.KEY_NAME)
    await m.answer("✅ Key removed. Buying is off.")


@router.message(Command("stats"))
async def stats(m: Message):
    s = await db.stats()
    await m.answer(f"📊 <b>Stats</b>\n👥 Users: {s['users']} (active {s['active_users']})\n"
                   f"🤖 Bots: {s['bots']} (running {s['running']})\n💰 Revenue: ₹{money(s['revenue'])}")


@router.message(Command("plans_admin"))
async def plans_admin(m: Message):
    rows = await db.plans_all()
    await m.answer("\n".join(
        f"#{r['id']} {r['emoji']} {html.escape(r['name'])} • ₹{money(r['price'])} • {r['days']}d • "
        f"{r['max_bots']} bots • {r['ram_mb']}MB {'' if r['active'] else '(off)'}" for r in rows) or "No plans.")


@router.message(Command("addplan"))
async def addplan(m: Message):
    p = [x.strip() for x in args(m).split("|")]
    try:
        name, price, days, bots, ram = p[0], float(p[1]), int(p[2]), int(p[3]), int(p[4])
    except (IndexError, ValueError):
        return await m.answer("Usage: /addplan Name | price | days | bots | ram_mb | emoji")
    pid = await db.add_plan(name, price, days, bots, ram, p[5] if len(p) > 5 else "🚀")
    await m.answer(f"✅ Plan #{pid} added")


@router.message(Command("delplan"))
async def delplan(m: Message):
    a = args(m)
    if not a.isdigit():
        return await m.answer("Usage: /delplan id")
    await db.disable_plan(int(a))
    await m.answer("✅ Plan disabled")


@router.message(Command("grant"))
async def grant(m: Message):
    p = args(m).split()
    if len(p) < 2 or not p[0].isdigit() or not (td := util.parse_duration(p[1])):
        return await m.answer("Usage: /grant user_id 3d  (or 12h, 1d12h)  [bots] [ram_mb]")
    uid = int(p[0])
    bots = int(p[2]) if len(p) > 2 and p[2].isdigit() else config.GRANT_BOTS
    ram = int(p[3]) if len(p) > 3 and p[3].isdigit() else config.GRANT_RAM
    until = await db.extend(uid, td, bots, ram)
    await m.answer(f"🎁 Granted {util.human(td)} to <code>{uid}</code>\nActive until {util.fmt_dt(until)}\n{bots} bot(s) • {ram} MB")
    try:
        await m.bot.send_message(uid, f"🎁 <b>Free hosting unlocked!</b>\nYou got <b>{util.human(td)}</b> of free access.\n"
                                      f"📅 Until {util.fmt_dt(until)}\n🤖 {bots} bot slot(s) • 💾 {ram} MB\n\nSend /start to begin.")
    except Exception:
        await m.answer("(user hasn't started the bot yet — grant is saved, they'll see it after /start)")
    await runner.resume_user(uid)


@router.message(Command("revoke"))
async def revoke(m: Message):
    a = args(m)
    if not a.isdigit():
        return await m.answer("Usage: /revoke user_id")
    await db.revoke(int(a))
    await m.answer("✅ Access ended. Their bots pause within seconds.")


@router.message(Command("user"))
async def user(m: Message):
    a = args(m)
    u = await db.user(int(a)) if a.isdigit() else None
    if not u:
        return await m.answer("User not found.")
    bots = await db.user_bots(u["id"])
    await m.answer(f"👤 <code>{u['id']}</code> {html.escape(u['name'] or '')} @{u['username'] or '-'}\n"
                   f"Active: {util.active(u)} • until {util.fmt_dt(u['sub_until']) if u['sub_until'] else '-'}\n"
                   f"Limits: {u['max_bots']} bots, {u['ram_mb']} MB\n"
                   + "\n".join(f"#{b['id']} {html.escape(b['name'])} — {b['status']}" for b in bots))


@router.message(Command("killbot"))
async def killbot(m: Message):
    a = args(m)
    if not a.isdigit():
        return await m.answer("Usage: /killbot bot_id")
    await runner.stop(int(a))
    await m.answer("⏹ Stopped.")


@router.message(Command("broadcast"))
async def broadcast(m: Message):
    t = args(m)
    if not t:
        return await m.answer("Usage: /broadcast text")
    ok = 0
    for uid in await db.all_user_ids():
        try:
            await m.bot.send_message(uid, t)
            ok += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    await m.answer(f"📣 Sent to {ok}")
