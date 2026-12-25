from aiogram.types import InlineKeyboardButton as B, InlineKeyboardMarkup as M
import config
from util import money

ST = {"running": "🟢", "stopped": "⚪", "crashed": "🔴", "installing": "🟡", "suspended": "⏸"}


def home():
    return M(inline_keyboard=[
        [B(text="🤖 My Bots", callback_data="bots"), B(text="➕ New Bot", callback_data="newbot")],
        [B(text="💎 Buy Plan", callback_data="plans"), B(text="👤 Account", callback_data="acct")],
        [B(text="💬 Support", url=f"https://t.me/{config.SUPPORT}")],
    ])


def back(to="home"):
    return M(inline_keyboard=[[B(text="⬅️ Back", callback_data=to)]])


def plans(rows):
    kb = [[B(text=f"{r['emoji']} {r['name']} • ₹{money(r['price'])} / {r['days']}d", callback_data=f"plan:{r['id']}")] for r in rows]
    kb.append([B(text="⬅️ Back", callback_data="home")])
    return M(inline_keyboard=kb)


def plan(pid):
    return M(inline_keyboard=[[B(text="💳 Buy Now", callback_data=f"buy:{pid}")], [B(text="⬅️ Plans", callback_data="plans")]])


def pay(oid, url):
    return M(inline_keyboard=[
        [B(text="💸 Pay via UPI", url=url)],
        [B(text="🔄 I've Paid — Verify", callback_data=f"chk:{oid}")],
        [B(text="✖️ Cancel", callback_data=f"cancel:{oid}")]])


def bots(rows):
    kb = [[B(text=f"{ST.get(r['status'],'•')} {r['name']}", callback_data=f"bot:{r['id']}")] for r in rows]
    kb.append([B(text="➕ New Bot", callback_data="newbot")])
    kb.append([B(text="⬅️ Back", callback_data="home")])
    return M(inline_keyboard=kb)


def bot_menu(bid, status):
    main = B(text="⏹ Stop", callback_data=f"stop:{bid}") if status == "running" else B(text="▶️ Start", callback_data=f"run:{bid}")
    return M(inline_keyboard=[
        [main, B(text="🔄 Restart", callback_data=f"rst:{bid}")],
        [B(text="📜 Logs", callback_data=f"logs:{bid}"), B(text="📤 Upload / Update", callback_data=f"up:{bid}")],
        [B(text="🗑 Delete", callback_data=f"del:{bid}"), B(text="⬅️ Back", callback_data="bots")]])


def upload(bid):
    return M(inline_keyboard=[[B(text="🚀 Deploy (install + run)", callback_data=f"dep:{bid}")],
                              [B(text="⬅️ Cancel", callback_data=f"bot:{bid}")]])


def confirm_del(bid):
    return M(inline_keyboard=[[B(text="⚠️ Yes, delete", callback_data=f"delok:{bid}"), B(text="No", callback_data=f"bot:{bid}")]])


def cancel():
    return M(inline_keyboard=[[B(text="✖️ Cancel", callback_data="home")]])
