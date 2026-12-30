"""Windows DPAPI (current user), stdlib only: encrypted text that only this Windows login can read.

The format is shared by the hub's modules (claude-config skill `orpheus-secrets`), so don't change the
entropy. It is a label, not a password: any program running as you can decrypt.
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes

_ENTROPY = b"orpheus.secrets.v1"
_UI_FORBIDDEN = 0x1


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _blob(data: bytes):
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))), buf  # keep buf alive


def _dpapi(data: bytes, protect_: bool) -> bytes:
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    fn = crypt32.CryptProtectData if protect_ else crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob), ctypes.c_void_p,
                   ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    fn.restype = wintypes.BOOL
    inp, _keep_in = _blob(data)
    ent, _keep_ent = _blob(_ENTROPY)
    out = _Blob()
    if not fn(ctypes.byref(inp), None, ctypes.byref(ent), None, None, _UI_FORBIDDEN, ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def protect(text: str) -> str:
    return base64.b64encode(_dpapi(text.encode(), True)).decode()


def unprotect(blob: str) -> str | None:
    """None if it can't be decrypted here (damaged, another PC or login)."""
    try:
        return _dpapi(base64.b64decode(blob, validate=True), False).decode()
    except (OSError, ValueError):
        return None
