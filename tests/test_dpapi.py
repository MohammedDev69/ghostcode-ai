from __future__ import annotations

import pytest

from windows.dpapi import DPAPIError, protect, protect_text, unprotect, unprotect_text


def test_text_roundtrip_ascii():
    token = protect_text("sk-test-api-key-1234567890")
    assert token and token != "sk-test-api-key-1234567890"
    assert unprotect_text(token) == "sk-test-api-key-1234567890"


def test_text_roundtrip_unicode():
    value = "clé-🔑-コード-\u0e01\u0e02"
    assert unprotect_text(protect_text(value)) == value


def test_empty_values_are_empty():
    assert protect_text("") == ""
    assert unprotect_text("") == ""


def test_large_payload_roundtrip():
    value = "A" * 100_000
    assert unprotect_text(protect_text(value)) == value


def test_encryption_is_not_deterministic():
    first = protect(b"same input")
    second = protect(b"same input")
    assert first != second
    assert unprotect(first) == unprotect(second) == b"same input"


def test_tampered_blob_is_rejected():
    blob = protect(b"secret")
    with pytest.raises(DPAPIError):
        unprotect(blob[: max(8, len(blob) // 2)])
    with pytest.raises(DPAPIError):
        unprotect(b"\x00" * 64)


def test_invalid_base64_is_rejected():
    with pytest.raises(DPAPIError):
        unprotect_text("!!! not base64 !!!")


def test_wrong_type_is_rejected():
    with pytest.raises(TypeError):
        protect("a string")  # type: ignore[arg-type]
