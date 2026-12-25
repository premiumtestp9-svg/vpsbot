from aiogram.types import InlineKeyboardButton as B, InlineKeyboardMarkup as M
import config
from util import money

ST = {"running": "🟢", "stopped": "⚪", "crashed": "🔴", "installing": "🟡", "suspended": "⏸"}

# Button colours (Bot API 9.4+): green / blue / red. No style = default.
GREEN, BLUE, RED = "success", "primary", "danger"


def btn(text, data=None, style=None, url=None):
    return B(text=text, callback_data=data, style=style, url=url)


def home():
    return M(inline_keyboard=[
        [btn("💎 Buy Premium Plan", "plans", GREEN)],
        [btn("🤖 My Bots", "bots", BLUE), btn("➕ New Bot", "newbot", BLUE)],
        [btn("👤 Account", "acct"), btn("💬 Support", url=f"https://t.me/{config.SUPPORT}")],
    ])


def back(to="home"):
    return M(inline_keyboard=[[btn("⬅️ Back", to)]])


def plans(rows):
    kb = [[btn(f"{r['emoji']} {r['name']}  •  ₹{money(r['price'])} / {r['days']}d", f"plan:{r['id']}", BLUE)]
          for r in rows]
    kb.append([btn("⬅️ Back", "home")])
    return M(inline_keyboard=kb)


def plan(pid):
    return M(inline_keyboard=[[btn("💳 Buy Now", f"buy:{pid}", GREEN)], [btn("⬅️ All Plans", "plans")]])


def pay(oid, url):
    return M(inline_keyboard=[
        [btn("💸 Pay via UPI", style=GREEN, url=url)],
        [btn("🔄 I've Paid — Verify", f"chk:{oid}", BLUE)],
        [btn("✖️ Cancel Order", f"cancel:{oid}", RED)]])


def bots(rows):
    kb = [[btn(f"{ST.get(r['status'], '•')} {r['name']}", f"bot:{r['id']}", BLUE)] for r in rows]
    kb.append([btn("➕ New Bot", "newbot", GREEN)])
    kb.append([btn("⬅️ Back", "home")])
    return M(inline_keyboard=kb)


def bot_menu(bid, status):
    main = (btn("⏹ Stop", f"stop:{bid}", RED) if status == "running"
            else btn("▶️ Start", f"run:{bid}", GREEN))
    return M(inline_keyboard=[
        [main, btn("🔄 Restart", f"rst:{bid}", BLUE)],
        [btn("📤 Upload", f"up:{bid}", BLUE), btn("🚀 Deploy", f"dep:{bid}", GREEN)],
        [btn("📜 Logs", f"logs:{bid}"), btn("💾 Backup", f"bak:{bid}", BLUE)],
        [btn("🗑 Delete", f"del:{bid}", RED), btn("⬅️ Back", "bots")]])


def upload(bid):
    return M(inline_keyboard=[[btn("🚀 Deploy (install + run)", f"dep:{bid}", GREEN)],
                              [btn("✖️ Cancel", f"bot:{bid}", RED)]])


def confirm_del(bid):
    return M(inline_keyboard=[[btn("⚠️ Yes, delete", f"delok:{bid}", RED), btn("No, keep it", f"bot:{bid}", BLUE)]])


def cancel():
    return M(inline_keyboard=[[btn("✖️ Cancel", "home", RED)]])
