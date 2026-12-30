"""This PC's secrets: `<data folder>/secrets.dpapi.json`, one DPAPI blob per random id.

Kept out of the database so that a synced or copied database never carries one PC's ciphertext over
another's (Orpheus's sync leaves files with "secrets" in the name alone). Writes are locked (threads
and processes) and atomic. An item that can't be decrypted is left exactly as it is.
"""

from __future__ import annotations

import json
import msvcrt
import os
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import dpapi, settings

NAME = "secrets.dpapi.json"
_lock = threading.RLock()


def path() -> Path:
    return settings.data_dir() / NAME


@contextmanager
def _locked() -> Iterator[Path]:
    """One writer at a time: the desktop app and the hub's copy may both be running."""
    p = path()
    with _lock, open(p.with_name(NAME + ".lock"), "a+b") as f:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)  # waits about 10 s, then OSError
        try:
            yield p
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def _read(p: Path) -> dict[str, str]:
    """The stored blobs. ValueError if the file is damaged."""
    try:
        raw = p.read_bytes()
    except FileNotFoundError:
        return {}
    d = json.loads(raw)
    if not isinstance(d, dict) or d.get("version") != 1 or not isinstance(d.get("items"), dict):
        raise ValueError("not a secrets file")
    return d["items"]


def _write(p: Path, items: dict[str, str]) -> None:
    fd, tmp = tempfile.mkstemp(prefix=NAME + ".", suffix=".tmp", dir=p.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "items": items}, f)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(20):  # a virus scanner can hold the old file open for a moment
            try:
                os.replace(tmp, p)
                return
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.1)
    finally:
        Path(tmp).unlink(missing_ok=True)


def get(ref: str) -> str | None:
    """The secret, or None if it's missing or can't be read. Never changes anything."""
    try:
        with _locked() as p:
            blob = _read(p).get(ref)
    except (OSError, ValueError):
        return None
    return dpapi.unprotect(blob) if isinstance(blob, str) else None


def put(ref: str, value: str) -> None:
    """Save (OSError if that fails). A damaged file is set aside, not destroyed."""
    blob = dpapi.protect(value)
    with _locked() as p:
        try:
            items = _read(p)
        except ValueError:
            os.replace(p, p.with_name(f"{NAME}.damaged-{time.time_ns()}"))
            items = {}
        _write(p, {**items, ref: blob})


def delete(ref: str) -> None:
    with _locked() as p:
        try:
            items = _read(p)
        except ValueError:
            return  # damaged: there's no single entry to take out
        if items.pop(ref, None) is not None:
            _write(p, items)
