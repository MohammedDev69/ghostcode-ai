"""Windows DPAPI wrapper used to protect the API key at rest.

CryptProtectData / CryptUnprotectData run entirely in the current user's
security context and never require elevation.  A blob can only be decrypted by
the same Windows user on the same machine, which is exactly the scope of this
application's configuration.
"""

from __future__ import annotations

import base64
import ctypes
import os
from ctypes import wintypes

CRYPTPROTECT_UI_FORBIDDEN = 0x1

_IS_WINDOWS = os.name == "nt"


class DPAPIError(RuntimeError):
    """Raised when DPAPI refuses to protect or unprotect a payload."""


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(data)
    blob = _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    # The caller must keep the buffer alive alongside the blob.
    return blob, buffer


def _crypt32() -> ctypes.WinDLL:
    if not _IS_WINDOWS:
        raise DPAPIError("Windows DPAPI is only available on Windows")
    dll = ctypes.WinDLL("crypt32", use_last_error=True)
    dll.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    dll.CryptProtectData.restype = wintypes.BOOL
    dll.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    dll.CryptUnprotectData.restype = wintypes.BOOL
    return dll


def _local_free() -> ctypes.WinDLL:
    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    dll.LocalFree.argtypes = [ctypes.c_void_p]
    dll.LocalFree.restype = ctypes.c_void_p
    return dll


def _free(pointer) -> None:
    _local_free().LocalFree(pointer)


def _last_error_message(dll: ctypes.WinDLL) -> str:
    code = ctypes.get_last_error()
    try:
        return ctypes.FormatError(code).strip() or f"error {code}"
    except Exception:  # pragma: no cover - defensive
        return f"error {code}"


def protect(data: bytes) -> bytes:
    """Encrypt *data* for the current Windows user. Returns raw DPAPI blob."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data must be bytes")
    dll = _crypt32()
    in_blob, in_buffer = _blob(bytes(data))
    out_blob = _DataBlob()
    ok = dll.CryptProtectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise DPAPIError(f"DPAPI encryption failed: {_last_error_message(dll)}")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        _free(out_blob.pbData)


def unprotect(blob: bytes) -> bytes:
    """Decrypt a raw DPAPI blob for the current Windows user."""
    if not blob:
        raise DPAPIError("No encrypted payload supplied")
    dll = _crypt32()
    in_blob, in_buffer = _blob(bytes(blob))
    out_blob = _DataBlob()
    ok = dll.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise DPAPIError(f"DPAPI decryption failed: {_last_error_message(dll)}")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        _free(out_blob.pbData)


def protect_text(text: str) -> str:
    """Encrypt a string and return a portable base64 representation."""
    if text == "":
        return ""
    return base64.b64encode(protect(text.encode("utf-8"))).decode("ascii")


def unprotect_text(token: str) -> str:
    """Reverse :func:`protect_text`. Raises :class:`DPAPIError` on bad input."""
    if not token:
        return ""
    try:
        raw = base64.b64decode(token.encode("ascii"), validate=True)
    except Exception as exc:
        raise DPAPIError("Encrypted value is not valid base64") from exc
    return unprotect(raw).decode("utf-8")
