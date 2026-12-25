"""Process manager: each user bot = isolated subprocess (own uid, clean env, rlimits)."""
import asyncio
import logging
import os
import resource
import shutil
import signal
import sys
import time
from pathlib import Path
import config, db, files

log = logging.getLogger("runner")
procs: dict[int, asyncio.subprocess.Process] = {}
recent: dict[int, list] = {}
INSTALL_SEM = asyncio.Semaphore(2)
tg = None  # aiogram Bot, set by init()
IS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0


def root_dir():
    return Path(config.DATA_DIR) / "bots"


def bot_dir(bid):
    return root_dir() / str(bid)


def uid_of(bid):
    return 20000 + bid


def fix_perms(bid):
    d = bot_dir(bid)
    if not d.exists() or not IS_ROOT:
        return
    u = uid_of(bid)
    for dp, dn, fn in os.walk(d):
        os.lchown(dp, u, u)
        for f in fn:
            try:
                os.lchown(os.path.join(dp, f), u, u)
            except OSError:
                pass
    os.chmod(d, 0o700)


def _preexec(bid, ram_mb):
    def f():
        os.setsid()
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_FSIZE, (300 * 1024 * 1024,) * 2)
        if ram_mb:
            lim = ram_mb * 1024 * 1024 * 2  # virtual mem cap (python reserves extra)
            resource.setrlimit(resource.RLIMIT_AS, (lim, lim))
        if IS_ROOT:
            resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
            u = uid_of(bid)
            os.setgroups([])
            os.setgid(u)
            os.setuid(u)
    return f


def _env(bid, extra=None):
    d = bot_dir(bid)
    (d / ".tmp").mkdir(exist_ok=True)
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(d), "TMPDIR": str(d / ".tmp"), "TZ": "UTC", "LANG": "C.UTF-8",
        "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": f"{d / '.deps'}:{d}", "PIP_NO_CACHE_DIR": "1",
    }
    env.update(extra or {})
    return env


def init_storage():
    root_dir().mkdir(parents=True, exist_ok=True)
    for p in (Path(config.DATA_DIR), root_dir()):
        try:
            os.chmod(p, 0o711)
        except OSError:
            pass
    if not IS_ROOT:
        log.warning("NOT running as root: user bots share this uid (no file isolation)!")


def notify(uid, text, markup=None):
    if tg:
        async def _s():
            try:
                await tg.send_message(uid, text, reply_markup=markup)
            except Exception:
                pass
        asyncio.create_task(_s())


def _trim_log(p: Path):
    try:
        if p.exists() and not p.is_symlink() and p.stat().st_size > 1_000_000:
            data = p.read_bytes()[-200_000:]
            p.write_bytes(data)
    except OSError:
        pass


async def start(bid) -> bool:
    if bid in procs and procs[bid].returncode is None:
        return True
    b = await db.bot(bid)
    if not b:
        return False
    d = bot_dir(bid)
    if not b["entry"] or not (d / b["entry"]).is_file():
        await db.set_status(bid, "stopped", "stopped")
        return False
    u = await db.user(b["user_id"])
    extra = await db.get_env(bid)
    _trim_log(d / "bot.log")
    fd = os.open(d / "bot.log", os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        if IS_ROOT:
            os.fchown(fd, uid_of(bid), uid_of(bid))
        p = await asyncio.create_subprocess_exec(
            sys.executable, b["entry"], cwd=str(d), env=_env(bid, extra),
            stdin=asyncio.subprocess.DEVNULL, stdout=fd, stderr=fd,
            preexec_fn=_preexec(bid, (u["ram_mb"] if u else 256)))
    finally:
        os.close(fd)
    procs[bid] = p
    await db.set_status(bid, "running", "running")
    return True


def _kill_uid(bid):
    """Kill leftovers that escaped the process group (setsid / daemonised)."""
    if not IS_ROOT:
        return
    want = str(uid_of(bid))
    for _ in range(3):
        found = False
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open(f"/proc/{pid}/status") as f:
                    info = f.read()
                uids = next(l for l in info.splitlines() if l.startswith("Uid:")).split()[1:]
                if want in uids and "State:\tZ" not in info:
                    os.kill(int(pid), signal.SIGKILL)
                    found = True
            except (OSError, StopIteration):
                pass
        if not found:
            break


async def stop(bid, status="stopped", desired="stopped"):
    p = procs.pop(bid, None)
    if p:
        if p.returncode is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(p.wait(), 5)
            except asyncio.TimeoutError:
                pass
        try:
            os.killpg(p.pid, signal.SIGKILL)  # leftovers
        except ProcessLookupError:
            pass
    _kill_uid(bid)
    await db.set_status(bid, status, desired)


async def _pip(bid):
    d = bot_dir(bid)
    p = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-warn-script-location",
        "--target", str(d / ".deps"), "-r", "requirements.txt",
        cwd=str(d), env=_env(bid), stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, preexec_fn=_preexec(bid, None))
    try:
        out, _ = await asyncio.wait_for(p.communicate(), 300)
    except asyncio.TimeoutError:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        return 1, b"pip timed out (5 min)"
    return p.returncode, out


async def deploy(bid, uid, markup=None):
    async def say(t):
        notify(uid, t, markup)
    async with INSTALL_SEM:
        await db.set_status(bid, "installing", "stopped")
        d = bot_dir(bid)
        entry = files.detect_entry(d)
        if not entry:
            await db.set_status(bid, "stopped", "stopped")
            return await say("❌ No <code>.py</code> file found. Upload your bot file first.")
        await db.set_entry(bid, entry)
        bad = files.bad_requirements(d)
        if bad:
            await db.set_status(bid, "stopped", "stopped")
            return await say("❌ requirements.txt must not contain option lines (starting with <code>-</code>).")
        fix_perms(bid)
        if (d / "requirements.txt").is_file():
            rc, out = await _pip(bid)
            if rc != 0:
                await db.set_status(bid, "stopped", "stopped")
                tail = out.decode(errors="replace")[-1500:]
                import html
                return await say(f"❌ <b>Install failed</b>\n<pre>{html.escape(tail)}</pre>")
        fix_perms(bid)
    ok = await start(bid)
    await say(f"✅ <b>Deployed!</b> Running <code>{entry}</code>" if ok else "❌ Could not start.")


async def resume_user(uid):
    for r in await db.suspended_of(uid):
        await start(r["id"])
        notify(uid, "▶️ Plan renewed — your paused bot(s) are running again.")


async def restore():
    for r in await db.restore_list():
        try:
            await start(r["id"])
        except Exception:
            log.exception("restore %s", r["id"])


async def _delayed_restart(bid, delay):
    await asyncio.sleep(delay)
    b = await db.bot(bid)
    if b and b["desired"] == "running" and bid not in procs:
        await start(bid)


async def supervisor():
    while True:
        await asyncio.sleep(5)
        try:
            for r in await db.expired_running():
                await stop(r["id"], "suspended", "running")
                notify(r["user_id"], f"⏸ Your plan expired — bot <b>{r['name']}</b> paused.\nRenew and it resumes automatically.")
            for bid, p in list(procs.items()):
                if p.returncode is None:
                    continue
                procs.pop(bid, None)
                b = await db.bot(bid)
                if not b or b["desired"] != "running":
                    continue
                now = time.time()
                lst = [t for t in recent.get(bid, []) if now - t < 600] + [now]
                recent[bid] = lst
                if len(lst) > 5:
                    await db.set_status(bid, "crashed", "stopped")
                    import html
                    notify(b["user_id"], f"🔴 Bot <b>{html.escape(b['name'])}</b> keeps crashing — stopped.\n"
                                         f"<pre>{html.escape(files.tail_log(bot_dir(bid), 1200))}</pre>")
                else:
                    await db.set_status(bid, "crashed")
                    asyncio.create_task(_delayed_restart(bid, min(30, 3 * len(lst))))
        except Exception:
            log.exception("supervisor")


def wipe(bid):
    shutil.rmtree(bot_dir(bid), ignore_errors=True)
