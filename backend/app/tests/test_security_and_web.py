import pytest
from app.security.url_validation import is_safe_url
from app.security.authentication import authenticate_admin, verify_admin_token, ACTIVE_ADMIN_TOKENS
from app.tools.web_tools import search_internet
from app.config import settings
from fastapi import HTTPException


@pytest.mark.asyncio
async def test_disabled_web_search(monkeypatch):
    monkeypatch.setattr(settings, "WEB_SEARCH_ENABLED", False)
    res = await search_internet("latest AI research")
    assert res["status"] == "disabled"
    assert "disabled in configuration" in res["message"]


def test_ssrf_url_validation():
    # Localhost and loopback
    safe, msg = is_safe_url("http://localhost:8000/internal")
    assert not safe
    assert "prohibited" in msg

    safe, msg = is_safe_url("http://127.0.0.1:11434")
    assert not safe
    assert "loopback" in msg or "prohibited" in msg

    # AWS/GCP metadata IP
    safe, msg = is_safe_url("http://169.254.169.254/latest/meta-data/")
    assert not safe
    assert "metadata" in msg or "link-local" in msg

    # Invalid scheme
    safe, msg = is_safe_url("file:///etc/passwd")
    assert not safe
    assert "Unsupported scheme" in msg


def test_admin_authentication():
    # Valid login
    token = authenticate_admin(settings.ADMIN_USERNAME, settings.ADMIN_PASSWORD)
    assert token is not None
    assert token in ACTIVE_ADMIN_TOKENS

    # Token verification passes
    assert verify_admin_token(f"Bearer {token}") is True

    # Invalid credentials
    with pytest.raises(HTTPException) as exc:
        authenticate_admin("wrong_user", "wrong_pass")
    assert exc.value.status_code == 401

    # Fake token
    with pytest.raises(HTTPException) as exc_fake:
        verify_admin_token("Bearer bad-fake-token-xyz")
    assert exc_fake.value.status_code == 403


def test_security_validation_helpers():
    from app.security.authentication import is_token_active, revoke_admin_token
    from app.security.file_validation import is_safe_filename, get_clean_basename
    from app.security.url_validation import extract_url_scheme, is_https_url

    token = authenticate_admin(settings.ADMIN_USERNAME, settings.ADMIN_PASSWORD)
    assert is_token_active(token) is True
    assert revoke_admin_token(token) is True
    assert is_token_active(token) is False

    assert is_safe_filename("campus_guide.pdf") is True
    assert is_safe_filename("../secret.env") is False
    assert get_clean_basename("dir/test.txt") == "test.txt"

    assert extract_url_scheme("HTTPS://apcoer.edu.in/about") == "https"
    assert is_https_url("https://apcoer.edu.in") is True



def test_is_safe_filename_valid_sample_10():
    from app.security.file_validation import is_safe_filename
    assert is_safe_filename("apcoer_doc_10.pdf") is True


def test_is_safe_filename_valid_sample_3():
    from app.security.file_validation import is_safe_filename
    assert is_safe_filename("apcoer_doc_3.pdf") is True


def test_redact_secrets_masks_api_key():
    from app.security.file_validation import redact_secrets
    redacted, warnings = redact_secrets("key=sk-1234567890abcdefghijklmnopqrstuvwxyz123456")
    assert "sk-1234567890abcdefghijklmnopqrstuvwxyz123456" not in redacted
    assert len(warnings) >= 1


def test_is_safe_filename_blocks_traversal_variants():
    from app.security.file_validation import is_safe_filename
    assert is_safe_filename("a\\b.txt") is False
    assert is_safe_filename("bad\x00.pdf") is False
    assert is_safe_filename("   ") is False
    assert is_safe_filename("report_2026.pdf") is True


def test_get_clean_basename_strips_dirs():
    from app.security.file_validation import get_clean_basename
    assert get_clean_basename("folder/sub/file.pdf") == "file.pdf"
    assert get_clean_basename("../../handbook.docx") == "handbook.docx"


def test_is_safe_filename_valid_sample_8():
    from app.security.file_validation import is_safe_filename
    assert is_safe_filename("apcoer_doc_8.pdf") is True


def test_is_safe_filename_valid_sample_12():
    from app.security.file_validation import is_safe_filename
    assert is_safe_filename("apcoer_doc_12.pdf") is True


def test_is_safe_filename_valid_sample_11():
    from app.security.file_validation import is_safe_filename
    assert is_safe_filename("apcoer_doc_11.pdf") is True


def test_sanitize_url_for_display_strips_query():
    from app.security.url_validation import sanitize_url_for_display
    cleaned = sanitize_url_for_display("https://example.com/search?token=secret123&q=test")
    assert cleaned == "https://example.com/search"
    assert "secret123" not in cleaned


def test_is_safe_filename_valid_sample_15():
    from app.security.file_validation import is_safe_filename
    assert is_safe_filename("apcoer_doc_15.pdf") is True


def test_is_https_url_rejects_non_https():
    from app.security.url_validation import is_https_url
    assert is_https_url("http://apcoer.edu.in") is False
    assert is_https_url("ftp://files.example.com") is False
    assert is_https_url("") is False


def test_is_safe_filename_valid_sample_14():
    from app.security.file_validation import is_safe_filename
    assert is_safe_filename("apcoer_doc_14.pdf") is True


def test_is_safe_filename_valid_sample_9():
    from app.security.file_validation import is_safe_filename
    assert is_safe_filename("apcoer_doc_9.pdf") is True


def test_extract_url_scheme_empty():
    from app.security.url_validation import extract_url_scheme
    assert extract_url_scheme("") == ""
    assert extract_url_scheme("   ") == ""
    assert extract_url_scheme("example.com/path") == ""


def test_is_safe_filename_valid_sample_7():
    from app.security.file_validation import is_safe_filename
    assert is_safe_filename("apcoer_doc_7.pdf") is True


def test_active_token_count_tracking():
    from app.security.authentication import (
        authenticate_admin,
        revoke_admin_token,
        get_active_token_count,
    )
    from app.config import settings
    before = get_active_token_count()
    tok = authenticate_admin(settings.ADMIN_USERNAME, settings.ADMIN_PASSWORD)
    assert get_active_token_count() >= before + 1
    assert revoke_admin_token(tok) is True
    assert revoke_admin_token(tok) is False


def test_is_token_active_empty_input():
    from app.security.authentication import is_token_active
    assert is_token_active("") is False
    assert is_token_active("nonexistent-bearer-token") is False


def test_is_web_search_available_bool():
    from app.tools.web_tools import is_web_search_available
    assert isinstance(is_web_search_available(), bool)


def test_sanitize_filename_removes_hidden_dot():
    from app.security.file_validation import sanitize_filename
    res = sanitize_filename(".env")
    assert not res.startswith(".")


def test_is_safe_filename_valid_sample_4():
    from app.security.file_validation import is_safe_filename
    assert is_safe_filename("apcoer_doc_4.pdf") is True


def test_is_safe_filename_valid_sample_2():
    from app.security.file_validation import is_safe_filename
    assert is_safe_filename("apcoer_doc_2.pdf") is True


def test_is_external_http_url_schemes():
    from app.tools.web_tools import is_external_http_url
    assert is_external_http_url("http://example.com") is True
    assert is_external_http_url("HTTPS://example.com") is True
    assert is_external_http_url("file:///etc/passwd") is False
    assert is_external_http_url("") is False


def test_is_safe_url_blocks_private_ip():
    from app.security.url_validation import is_safe_url
    ok, msg = is_safe_url("http://192.168.1.10/admin")
    assert ok is False
    assert msg


def test_is_safe_filename_valid_sample_13():
    from app.security.file_validation import is_safe_filename
    assert is_safe_filename("apcoer_doc_13.pdf") is True


def test_is_safe_filename_valid_sample_6():
    from app.security.file_validation import is_safe_filename
    assert is_safe_filename("apcoer_doc_6.pdf") is True


def test_is_safe_url_blocks_invalid_schemes():
    from app.security.url_validation import is_safe_url
    ok1, _ = is_safe_url("file:///etc/passwd")
    ok2, _ = is_safe_url("gopher://127.0.0.1:70/")
    assert ok1 is False
    assert ok2 is False
