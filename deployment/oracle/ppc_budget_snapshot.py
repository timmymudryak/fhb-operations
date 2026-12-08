"""Keep a transaction-consistent recovery copy of the optional provider's budget and proof ledger."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import stat
import tempfile


def snapshot(folder):
    source = folder / "openai-budget.sqlite"
    if not source.exists() and not source.is_symlink():
        return
    metadata = source.lstat()
    if (not stat.S_ISREG(metadata.st_mode) or metadata.st_mode & 0o077
            or metadata.st_uid != os.geteuid()):
        raise ValueError("Unsafe PPC provider budget ledger")
    fd, name = tempfile.mkstemp(dir=folder, prefix=".provider-ledger-")
    os.close(fd)
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as original:
            with closing(sqlite3.connect(name)) as copy:
                original.backup(copy)
                if copy.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise ValueError("Invalid PPC provider budget backup")
                tables = {r[0] for r in copy.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
                if not {"enrollment", "sends"}.issubset(tables):
                    raise ValueError("Missing PPC provider budget binding")
        with open(name, "rb") as sealed:
            os.fsync(sealed.fileno())
        os.replace(name, folder / "openai-budget.verified.sqlite")
        parent = os.open(folder, os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    finally:
        Path(name).unlink(missing_ok=True)
