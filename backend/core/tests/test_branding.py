"""Branding rules without a database (ADR-0060): the accent's contrast, the logo's real type,
and how a brand reaches an email."""

from __future__ import annotations

import pytest

from hirevion_core.branding import DEFAULT_BRAND, Brand, contrast_with_white, logo_type
from hirevion_core.mail.render import render

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


@pytest.mark.parametrize(
    ("color", "carries_white_text"),
    [
        ("#000000", True),
        ("#4f46e5", True),
        ("#1f6feb", True),
        ("#ffcc00", False),
        ("#ffffff", False),
    ],
)
def test_the_accent_must_carry_white_text(color: str, carries_white_text: bool) -> None:
    assert (contrast_with_white(color) >= 4.5) is carries_white_text


def test_white_on_black_is_21_to_1() -> None:
    assert contrast_with_white("#000000") == pytest.approx(21.0)


@pytest.mark.parametrize(
    ("data", "kind"),
    [
        (PNG, "image/png"),
        (b"\xff\xd8\xff\xe0" + b"\x00" * 16, "image/jpeg"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
        (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', None),
        (b"GIF89a", None),
        (b"", None),
    ],
)
def test_the_logo_type_comes_from_its_bytes(data: bytes, kind: str | None) -> None:
    assert logo_type(data) == kind


def test_an_email_shows_the_brand_and_buttons_take_its_accent() -> None:
    look = Brand(name="Acme Hiring", accent_color="#0b6e4f", logo_path="/api/v1/branding/logos/ab")
    mail = render(
        "invitation",
        "en-IN",
        {
            "name": "Asha",
            "inviter": "Ravi",
            "organization": "Acme",
            "link": "https://app.example/x",
            "hours": "48",
        },
        look.as_mail("https://app.example/"),
    )
    assert 'src="https://app.example/api/v1/branding/logos/ab"' in mail.html
    assert 'alt="Acme Hiring"' in mail.html
    assert "background:#0b6e4f" in mail.html
    assert "#4f46e5" not in mail.html
    assert "Acme Hiring · sent with Hirevion" in mail.html


def test_a_queued_brand_is_read_back_checked() -> None:
    sha = "a" * 64
    good = Brand.from_payload(
        {"name": "Acme", "accent": "#0b6e4f", "logo_path": f"/api/v1/branding/logos/{sha}"}
    )
    assert good.as_mail("https://app.example") == {
        "name": "Acme",
        "accent": "#0b6e4f",
        "logo_url": f"https://app.example/api/v1/branding/logos/{sha}",
    }
    hostile = Brand.from_payload(
        {"name": "", "accent": "red;background:url(x)", "logo_path": "https://evil.example/x"}
    )
    assert hostile == DEFAULT_BRAND
    assert Brand.from_payload(None) == DEFAULT_BRAND


def test_without_a_brand_an_email_looks_as_before() -> None:
    mail = render(
        "invitation",
        "en-US",
        {
            "name": "Asha",
            "inviter": "Ravi",
            "organization": "Acme",
            "link": "https://app.example/x",
            "hours": "48",
        },
    )
    assert "background:#4f46e5" in mail.html
    assert "<img" not in mail.html
    assert "sent with Hirevion" not in mail.html
    assert DEFAULT_BRAND.name == "Hirevion"
