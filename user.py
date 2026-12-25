import asyncio
import html
import logging
import os
import re
import tempfile
import zipfile
from aiogram import Router, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery, FSInputFile
import db, kb, gateway, payments, runner, files, config, util
from util import money

router = Router()
RESERVED = {"PATH", "HOME", "TMPDIR", "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "TZ", "LANG"}


class NewBot(StatesGroup):
    name = State()


class Up(StatesGroup):
    files = State()


async def home_text(uid, name):
    u = await db.user(uid)
    if util.active(u):
        n = await db.count_bots(uid)
        card = (f"💎 <b>Plan:</b> Active ✅\n"
                f"📅 <b>Till:</b> {util.fmt_dt(u['sub_until'])}\n"
                f"🤖 <b>Bots:</b> {n}/{u['max_bots']}\n"
                f"💾 <b>RAM:</b> {u['ram_mb']} MB per bot")
    else:
        card = "🔒 <b>No active plan</b>\nBuy a plan to start hosting your bots."
    return (f"👑 <b>{html.escape(config.BRAND)}</b>\n<i>Premium Python bot hosting • 24/7</i>\n\n"
            f"Hey <b>{html.escape(name)}</b> 👋\n"
            f"<blockquote>{card}</blockquote>\n"
            f"⚡ <b>Upload → Auto install → Live</b>")


async def show(c: CallbackQuery, text, markup):
    try:
        await c.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:
        pass
    await c.answer()


@router.message(CommandStart())
async def start(m: Message, state: FSMContext):
    await state.clear()
    await db.upsert_user(m.from_user)
    await m.answer(await home_text(m.from_user.id, m.from_user.first_name), reply_markup=kb.home())


@router.callback_query(F.data == "home")
async def home(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await show(c, await home_text(c.from_user.id, c.from_user.first_name), kb.home())


@router.callback_query(F.data == "acct")
async def acct(c: CallbackQuery):
    await show(c, await home_text(c.from_user.id, c.from_user.first_name), kb.back())


# ---------- plans & payment ----------
@router.callback_query(F.data == "plans")
async def plans(c: CallbackQuery):
    rows = await db.plans_active()
    await show(c, "💎 <b>PREMIUM PLANS</b>\n<blockquote>⚡ 24/7 hosting\n♻️ Auto-restart\n📜 Live logs</blockquote>\n"
                  "Choose your plan 👇" if rows else "No plans yet. Check back soon!",
               kb.plans(rows) if rows else kb.back())


@router.callback_query(F.data.startswith("plan:"))
async def plan(c: CallbackQuery):
    p = await db.plan(int(c.data[5:]))
    if not p or not p["active"]:
        return await c.answer("Plan unavailable", show_alert=True)
    await show(c, f"{p['emoji']} <b>{html.escape(p['name'])}</b>\n"
                  f"<blockquote>🤖 {p['max_bots']} bot slot(s)\n💾 {p['ram_mb']} MB RAM each\n"
                  f"📅 {p['days']} days validity</blockquote>\n"
                  f"💰 Price: <b>₹{money(p['price'])}</b>\n"
                  f"<i>Renewing adds days on top of your remaining time.</i>", kb.plan(p["id"]))


@router.callback_query(F.data.startswith("buy:"))
async def buy(c: CallbackQuery):
    p = await db.plan(int(c.data[4:]))
    if not p or not p["active"]:
        return await c.answer("Plan unavailable", show_alert=True)
    if not await gateway.api_key():
        return await c.answer("Payments are not set up yet. Contact support.", show_alert=True)
    await c.answer("Creating payment…")
    await db.upsert_user(c.from_user)
    oid = await db.create_order(c.from_user.id, p["id"], p["price"])
    try:
        pay = await gateway.create_payment(oid, float(p["price"]), c.from_user.id)
    except Exception as e:
        logging.getLogger("pay").warning("create payment: %s %s", type(e).__name__, e)
        await db.cancel_order(oid, c.from_user.id)
        return await c.message.edit_text("⚠️ Payment gateway busy. Try again in a minute.", reply_markup=kb.back("plans"))
    await db.set_gateway(oid, pay["gw_id"], pay["url"])
    expires = f"⏱ Pay before <b>{html.escape(str(pay['expires']))}</b> IST" if pay["expires"] else "⏱ Pay within 5 minutes"
    await c.message.edit_text(
        f"🧾 <b>ORDER #{oid}</b>\n"
        f"<blockquote>{p['emoji']} {html.escape(p['name'])} • {p['days']} days\n"
        f"💰 Pay exactly: <b>₹{money(pay['amount'])}</b></blockquote>\n"
        f"1️⃣ Tap <b>Pay via UPI</b>\n2️⃣ Scan the QR or open your UPI app\n"
        f"3️⃣ Plan activates automatically ⚡\n\n{expires}", reply_markup=kb.pay(oid, pay["url"]))


@router.callback_query(F.data.startswith("chk:"))
async def chk(c: CallbackQuery):
    oid = int(c.data[4:])
    o = await db.order(oid)
    if not o or o["user_id"] != c.from_user.id:
        return await c.answer("Order not found", show_alert=True)
    if o["status"] == "paid":
        return await c.answer("Already paid ✅", show_alert=True)
    if await payments.verify_and_complete(c.bot, oid):
        return await c.answer("Payment confirmed ✅", show_alert=True)
    await c.answer("Not received yet. Wait 10-20 sec and tap again.", show_alert=True)


@router.callback_query(F.data.startswith("cancel:"))
async def cancel(c: CallbackQuery):
    ok = await db.cancel_order(int(c.data[7:]), c.from_user.id)
    await show(c, "Order cancelled." if ok else "Can't cancel this order.", kb.back())


# ---------- bots ----------
async def _mine(c: CallbackQuery, bid):
    b = await db.bot(bid)
    if not b or b["user_id"] != c.from_user.id:
        await c.answer("Bot not found", show_alert=True)
        return None
    return b


async def _menu(c: CallbackQuery, b):
    b = await db.bot(b["id"])
    t = (f"🤖 <b>{html.escape(b['name'])}</b>\n"
         f"<blockquote>{kb.ST.get(b['status'], '')} <b>Status:</b> {b['status'].title()}\n"
         f"📄 <b>Entry:</b> <code>{html.escape(b['entry'] or 'upload files first')}</code>\n"
         f"🆔 <b>Bot ID:</b> <code>{b['id']}</code></blockquote>\n"
         f"🔑 <code>/setenv {b['id']} KEY=VALUE</code>")
    await show(c, t, kb.bot_menu(b["id"], b["status"]))


@router.callback_query(F.data == "bots")
async def bots(c: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = await db.user_bots(c.from_user.id)
    await show(c, "🤖 <b>Your bots</b>" if rows else "You have no bots yet. Tap ➕ New Bot.", kb.bots(rows))


@router.callback_query(F.data.startswith("bot:"))
async def bot_menu(c: CallbackQuery, state: FSMContext):
    await state.clear()
    b = await _mine(c, int(c.data[4:]))
    if b:
        await _menu(c, b)


@router.callback_query(F.data == "newbot")
async def newbot(c: CallbackQuery, state: FSMContext):
    u = await db.user(c.from_user.id)
    if not util.active(u):
        return await c.answer("Buy a plan first 💎", show_alert=True)
    if await db.count_bots(c.from_user.id) >= u["max_bots"]:
        return await c.answer("Bot limit reached for your plan", show_alert=True)
    await state.set_state(NewBot.name)
    await show(c, "🤖 <b>New bot</b>\n\nSend a name for your bot (e.g. <code>ShopBot</code>).", kb.cancel())


@router.message(NewBot.name, F.text)
async def newbot_name(m: Message, state: FSMContext):
    u = await db.user(m.from_user.id)
    if not util.active(u) or await db.count_bots(m.from_user.id) >= u["max_bots"]:
        await state.clear()
        return await m.answer("Plan expired or limit reached.", reply_markup=kb.back())
    name = re.sub(r"[^\w .-]", "", m.text)[:30].strip() or "bot"
    bid = await db.create_bot(m.from_user.id, name)
    await state.set_state(Up.files)
    await state.update_data(bid=bid)
    await m.answer(UPLOAD_HELP.format(name=html.escape(name)), reply_markup=kb.upload(bid))


UPLOAD_HELP = ("📤 <b>Upload files — {name}</b>\n\nSend as <b>documents</b>:\n"
               "<blockquote>1️⃣ <code>main.py</code> (or a <code>.zip</code> of the project)\n"
               "2️⃣ <code>requirements.txt</code></blockquote>\n"
               "Then tap <b>🚀 Deploy</b>.\n"
               "<i>Tip: put your token via /setenv instead of hardcoding it.</i>")


@router.callback_query(F.data.startswith("up:"))
async def up(c: CallbackQuery, state: FSMContext):
    b = await _mine(c, int(c.data[3:]))
    if not b:
        return
    await state.set_state(Up.files)
    await state.update_data(bid=b["id"])
    await show(c, UPLOAD_HELP.format(name=html.escape(b["name"])), kb.upload(b["id"]))


@router.message(Up.files, F.document)
async def got_file(m: Message, state: FSMContext):
    bid = (await state.get_data()).get("bid")
    b = await db.bot(bid) if bid else None
    if not b or b["user_id"] != m.from_user.id:
        await state.clear()
        return await m.answer("Open a bot first.", reply_markup=kb.back("bots"))
    if bid in runner.procs:
        await runner.stop(bid)  # never write into a dir while its code runs
    try:
        msg = await files.save_document(m.bot, m.document, runner.bot_dir(bid))
    except (ValueError, zipfile.BadZipFile) as e:
        return await m.answer(f"❌ {html.escape(str(e))}")
    runner.fix_perms(bid)
    await m.answer(f"{msg}\nSend more files or tap Deploy.", reply_markup=kb.upload(bid))


@router.message(F.document)
async def stray_file(m: Message):
    await m.answer("Open <b>🤖 My Bots → your bot → 📤 Upload</b> first, then send files.", reply_markup=kb.home())


@router.callback_query(F.data.startswith("dep:"))
async def deploy(c: CallbackQuery, state: FSMContext):
    b = await _mine(c, int(c.data[4:]))
    if not b:
        return
    if not util.active(await db.user(c.from_user.id)):
        return await c.answer("Plan expired — renew first 💎", show_alert=True)
    await state.clear()
    if b["id"] in runner.procs:
        await runner.stop(b["id"])
    await show(c, "⏳ <b>Installing & starting…</b>\nI'll message you when it's done.", kb.back("bots"))
    import asyncio
    asyncio.create_task(runner.deploy(b["id"], c.from_user.id, kb.back(f"bot:{b['id']}")))


@router.callback_query(F.data.startswith("run:"))
async def run(c: CallbackQuery):
    b = await _mine(c, int(c.data[4:]))
    if not b:
        return
    if not util.active(await db.user(c.from_user.id)):
        return await c.answer("Plan expired — renew first 💎", show_alert=True)
    if not await runner.start(b["id"]):
        return await c.answer("Upload files & Deploy first.", show_alert=True)
    await _menu(c, b)


@router.callback_query(F.data.startswith("stop:"))
async def stop(c: CallbackQuery):
    b = await _mine(c, int(c.data[5:]))
    if b:
        await runner.stop(b["id"])
        await _menu(c, b)


@router.callback_query(F.data.startswith("rst:"))
async def rst(c: CallbackQuery):
    b = await _mine(c, int(c.data[4:]))
    if not b:
        return
    if not util.active(await db.user(c.from_user.id)):
        return await c.answer("Plan expired — renew first 💎", show_alert=True)
    await runner.stop(b["id"])
    if not await runner.start(b["id"]):
        return await c.answer("Upload files & Deploy first.", show_alert=True)
    await _menu(c, b)


@router.callback_query(F.data.startswith("logs:"))
async def logs(c: CallbackQuery):
    b = await _mine(c, int(c.data[5:]))
    if b:
        await c.message.answer(f"📜 <b>{html.escape(b['name'])}</b> logs\n<pre>{html.escape(files.tail_log(runner.bot_dir(b['id'])))}</pre>")
        await c.answer()


BACKING_UP = set()


@router.callback_query(F.data.startswith("bak:"))
async def backup(c: CallbackQuery):
    b = await _mine(c, int(c.data[4:]))  # no plan check: users can always get their data
    if not b:
        return
    bid = b["id"]
    if bid in BACKING_UP:
        return await c.answer("Backup already in progress…")
    if b["status"] == "installing":
        return await c.answer("Wait for Deploy to finish.", show_alert=True)
    BACKING_UP.add(bid)
    fd, out = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    try:
        await c.answer("Preparing backup…")
        was_running = bid in runner.procs
        if was_running:
            await runner.stop(bid, "stopped", "running")  # pause for a clean database copy
        try:
            n = await asyncio.to_thread(files.make_backup, runner.bot_dir(bid), out,
                                        runner.uid_of(bid) if runner.IS_ROOT else None)
        finally:
            if was_running and util.active(await db.user(c.from_user.id)):
                await runner.start(bid)
        mb = os.path.getsize(out) / 1024 / 1024
        if not n:
            return await c.message.answer("No files to back up yet.")
        if mb > 50:
            return await c.message.answer(f"❌ Backup is {mb:.0f} MB. A bot can send 50 MB at most. Contact support.")
        note = f"\n⚠️ Over {config.MAX_UPLOAD_MB} MB, so it cannot be uploaded back here." if mb > config.MAX_UPLOAD_MB else ""
        await c.message.answer_document(
            FSInputFile(out, filename=f"{files.safe_name(b['name'])}_backup.zip"),
            caption=f"💾 <b>{html.escape(b['name'])}</b> • {n} file(s)\n"
                    f"<i>It may hold tokens and user data. Do not forward it.</i>{note}")
    except ValueError as e:
        await c.message.answer(f"❌ {html.escape(str(e))}")
    finally:
        BACKING_UP.discard(bid)
        os.unlink(out)


@router.callback_query(F.data.startswith("del:"))
async def delete(c: CallbackQuery):
    b = await _mine(c, int(c.data[4:]))
    if b:
        await show(c, f"Delete <b>{html.escape(b['name'])}</b> and all its files?", kb.confirm_del(b["id"]))


@router.callback_query(F.data.startswith("delok:"))
async def delok(c: CallbackQuery):
    b = await _mine(c, int(c.data[6:]))
    if b:
        await runner.stop(b["id"])
        runner.wipe(b["id"])
        await db.delete_bot(b["id"])
        rows = await db.user_bots(c.from_user.id)
        await show(c, "🗑 Deleted.", kb.bots(rows))


# ---------- env vars ----------
def _kv(m: Message):
    p = m.text.split(maxsplit=2)
    return p


@router.message(Command("setenv"))
async def setenv(m: Message):
    p = _kv(m)  # /setenv ID KEY=VALUE
    if len(p) < 3 or not p[1].isdigit() or "=" not in p[2]:
        return await m.answer("Usage: <code>/setenv BOT_ID KEY=VALUE</code>\nExample: <code>/setenv 5 BOT_TOKEN=123:abc</code>")
    b = await db.bot(int(p[1]))
    if not b or b["user_id"] != m.from_user.id:
        return await m.answer("Bot not found.")
    k, v = p[2].split("=", 1)
    k = k.strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", k) or k.upper() in RESERVED or k.upper().startswith(("LD_", "PYTHON")):
        return await m.answer("❌ Invalid or reserved variable name.")
    await db.set_env(b["id"], k, v.strip())
    try:
        await m.delete()  # hide secrets from chat
    except Exception:
        pass
    await m.answer(f"✅ <code>{html.escape(k)}</code> saved. Restart the bot to apply.")


@router.message(Command("delenv"))
async def delenv(m: Message):
    p = _kv(m)
    if len(p) < 3 or not p[1].isdigit():
        return await m.answer("Usage: <code>/delenv BOT_ID KEY</code>")
    b = await db.bot(int(p[1]))
    if not b or b["user_id"] != m.from_user.id:
        return await m.answer("Bot not found.")
    await m.answer("✅ Removed." if await db.del_env(b["id"], p[2].strip()) else "Key not found.")


@router.message(Command("env"))
async def envs(m: Message):
    p = m.text.split()
    if len(p) < 2 or not p[1].isdigit():
        return await m.answer("Usage: <code>/env BOT_ID</code>")
    b = await db.bot(int(p[1]))
    if not b or b["user_id"] != m.from_user.id:
        return await m.answer("Bot not found.")
    keys = list((await db.get_env(b["id"])).keys())
    await m.answer("🔑 " + (", ".join(f"<code>{html.escape(k)}</code>" for k in keys) or "No variables set."))
