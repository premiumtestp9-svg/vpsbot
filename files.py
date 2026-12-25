import os
import re
import shutil
import stat
import zipfile
from pathlib import Path
import config


def safe_name(n):
    return re.sub(r"[^A-Za-z0-9._-]", "_", n or "file")[:80]


def _inside(d: Path, target: Path):
    return str(target.resolve()).startswith(str(d.resolve()) + os.sep)


def _extract(zpath: Path, d: Path):
    limit = config.MAX_UNZIP_MB * 1024 * 1024
    n = 0
    with zipfile.ZipFile(zpath) as z:
        infos = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX")]
        if len(infos) > 2000 or sum(i.file_size for i in infos) > limit:
            raise ValueError("Zip too large (max %d MB / 2000 files)" % config.MAX_UNZIP_MB)
        tops = {i.filename.split("/")[0] for i in infos}
        strip = len(tops) == 1 and all("/" in i.filename for i in infos)
        for i in infos:
            rel = i.filename.split("/", 1)[1] if strip else i.filename
            target = d / rel
            if not rel or not _inside(d, target):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_symlink():
                target.unlink()
            with z.open(i) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            n += 1
    return n


async def save_document(bot, doc, d: Path):
    import asyncio
    if doc.file_size and doc.file_size > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise ValueError(f"File too large (max {config.MAX_UPLOAD_MB} MB)")
    d.mkdir(parents=True, exist_ok=True)
    name = safe_name(doc.file_name)
    tmp = d.parent / f".up_{d.name}_{name}"
    await bot.download(doc, destination=tmp)
    try:
        if name.lower().endswith(".zip"):
            n = await asyncio.to_thread(_extract, tmp, d)
            return f"📦 {name} extracted ({n} files)"
        target = d / name
        if target.is_symlink():
            target.unlink()
        if not _inside(d, target):
            raise ValueError("Bad file name")
        shutil.move(str(tmp), str(target))
        return f"📄 {name} saved"
    finally:
        if tmp.exists():
            tmp.unlink()


def make_backup(d: Path, out: str, owner=None):
    """Zip one bot folder. We run as root and the folder is user-controlled, so never
    follow symlinks and only take regular files owned by that bot's own uid."""
    top, n, total = str(d), 0, 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        if not os.path.isdir(top):
            return 0
        for root, dirs, names, rootfd in os.fwalk(top, follow_symlinks=False):
            dirs[:] = [x for x in dirs if x not in (".deps", ".tmp", "__pycache__")]
            for name in names:
                if root == top and name == "bot.log":
                    continue
                try:
                    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=rootfd)
                except OSError:
                    continue  # symlink, socket or vanished
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or (owner is not None and st.st_uid != owner):
                    os.close(fd)
                    continue
                with os.fdopen(fd, "rb") as src:
                    total += st.st_size
                    if total > 300 * 1024 * 1024 or n >= 5000:
                        raise ValueError("Bot folder is too large to back up")
                    with z.open(os.path.relpath(os.path.join(root, name), top), "w") as dst:
                        shutil.copyfileobj(src, dst)
                    n += 1
    return n


def detect_entry(d: Path):
    for c in ("main.py", "bot.py", "app.py", "run.py", "index.py"):
        if (d / c).is_file():
            return c
    py = sorted(p.name for p in d.glob("*.py"))
    return py[0] if py else None


def bad_requirements(d: Path):
    r = d / "requirements.txt"
    if not r.is_file():
        return []
    return [l.strip() for l in r.read_text(errors="ignore").splitlines() if l.strip().startswith("-")]


def tail_log(d: Path, n=3500):
    p = d / "bot.log"
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return "(no logs yet)"
    with os.fdopen(fd, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - n))
        return f.read().decode(errors="replace").strip() or "(empty)"
