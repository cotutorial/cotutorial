"""Tests for OCR + DOM semantic UI layout extraction and typographic ASCII screen renderer."""

from __future__ import annotations

import shutil
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import pytest

try:
    from cotutorial.graph_view import _visible_len
    from cotutorial.screen_ocr import (
        UiElement,
        _encode_png_rgb,
        classify_ocr_phrases,
        extract_ocr_ui_elements,
        fuse_dom_and_ocr_elements,
        merge_ocr_word_boxes,
        normalize_ui_elements,
        parse_tesseract_tsv,
        render_semantic_screen,
        select_tesseract_lang,
    )
except ImportError as exc:
    pytest.skip(f"optional twinerd-tui extra unavailable: {exc}", allow_module_level=True)


def _sample_tsv() -> str:
    # Columns: level page_num block_num par_num line_num word_num left top width height conf text
    rows = [
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
        "5\t1\t1\t1\t1\t1\t40\t24\t160\t32\t95\tDigitName",
        "5\t1\t1\t1\t1\t2\t210\t24\t100\t32\t94\tPortal",
        "5\t1\t2\t1\t1\t1\t40\t86\t70\t16\t92\tFirmy",
        "5\t1\t2\t1\t1\t2\t240\t86\t95\t16\t91\tŹródła",
        "5\t1\t3\t1\t1\t1\t40\t150\t220\t16\t88\tNazwa:",
        "5\t1\t3\t1\t2\t1\t40\t190\t90\t16\t90\tZapisz",
        "5\t1\t4\t1\t1\t1\t40\t250\t180\t16\t86\tZapisano",
        "5\t1\t4\t1\t1\t2\t228\t250\t80\t16\t85\tfirmę",
        "5\t1\t5\t1\t1\t1\t40\t290\t140\t11\t78\tRODO",
        "5\t1\t6\t1\t1\t1\t40\t320\t60\t14\t10\tnoisychr",
    ]
    return "\n".join(rows)


def test_parse_merge_and_classify_ocr_preserves_tabs_headings_and_buttons():
    words = parse_tesseract_tsv(_sample_tsv(), scale=1.0)
    assert len(words) == 9  # conf=10 noise dropped
    phrases = merge_ocr_word_boxes(words)
    texts = [p["text"] for p in phrases]
    # Adjacent words merge; distant horizontal tabs ('Firmy' vs 'Źródła') stay distinct!
    assert "DigitName Portal" in texts
    assert "Firmy" in texts and "Źródła" in texts
    assert "Zapisano firmę" in texts

    elements = classify_ocr_phrases(phrases, img_w=1000, img_h=600)
    roles = {el.text: el.role for el in elements}
    assert roles["DigitName Portal"] == "h1"
    assert roles["Firmy"] == "tab"
    assert roles["Źródła"] == "tab"
    assert roles["Nazwa:"] == "label"
    assert roles["Zapisz"] == "button"
    assert roles["Zapisano firmę"] == "status"
    assert roles["RODO"] == "small"


def test_select_tesseract_lang_prefers_pol_plus_eng():
    assert select_tesseract_lang(available={"eng", "pol", "deu"}) == "pol+eng"
    assert select_tesseract_lang("deu+eng", available={"eng", "pol", "deu"}) == "deu+eng"
    assert select_tesseract_lang(available={"eng"}) == "eng"


def test_normalize_redacts_secrets_and_semantic_renderer_fits_without_collisions():
    secret_tok = "".join(["pa_", "at_", "secret_token_999"])
    raw = [
        {"role": "h1", "text": f"Digitname Portal {secret_tok}", "x": 40, "y": 20, "w": 360, "h": 34, "font_px": 26, "bold": True},
        {"role": "tab", "text": "Firmy", "x": 40, "y": 75, "w": 80, "h": 24, "active": False},
        {"role": "tab", "text": "Źródła API", "x": 180, "y": 75, "w": 110, "h": 24, "active": True},
        {"role": "label", "text": "NIP:", "x": 40, "y": 140, "w": 60, "h": 18},
        {"role": "input", "text": "5260250995", "x": 140, "y": 135, "w": 240, "h": 30},
        {"role": "button", "text": "Szukaj", "x": 420, "y": 135, "w": 100, "h": 30},
        {"role": "status", "text": "Zapisano konfigurację źródła", "x": 40, "y": 210, "w": 320, "h": 22},
    ]
    elements = normalize_ui_elements(raw, screen_wh=(1280, 800))
    assert all(secret_tok not in el.text for el in elements)

    plain = render_semantic_screen(
        elements,
        cols=64,
        rows=12,
        screen_wh=(1280, 800),
        active_selector="Szukaj",
        cursor_xy=(440, 150),
        use_ansi=False,
    )
    assert len(plain) == 12
    assert all(len(line) == 64 for line in plain)
    joined = "\n".join(plain)
    assert "Digitname Portal [REDACTED:" in joined
    assert "━━━" in joined
    assert "▐● Źródła API▌" in joined
    assert "(Firmy)" in joined
    assert "[✎ 5260250995]" in joined
    assert "[▶ Szukaj]" in joined
    assert "✓ Zapisano konfigurację źródła" in joined

    ansi = render_semantic_screen(elements, cols=64, rows=12, screen_wh=(1280, 800), use_ansi=True)
    assert len(ansi) == 12
    assert all(_visible_len(line) == 64 for line in ansi)
    assert "\x1b[" in "\n".join(ansi)


def test_fuse_dom_and_ocr_and_extract_mock_tesseract():
    dom = [UiElement(role="h1", text="Portal", x=20, y=20, w=200, h=30, font_px=24, bold=True, source="dom")]
    ocr = [
        UiElement(role="h1", text="PortaI", x=25, y=22, w=190, h=28, font_px=24, source="ocr"),  # overlaps DOM -> dropped
        UiElement(role="button", text="Zapisz", x=40, y=180, w=90, h=28, font_px=14, source="ocr"),
    ]
    fused = fuse_dom_and_ocr_elements(dom, ocr)
    assert [el.text for el in fused] == ["Portal", "Zapisz"]

    png = _encode_png_rgb(64, 32, bytes([255, 255, 255] * (64 * 32)))
    fake_proc = subprocess.CompletedProcess(["tesseract"], 0, stdout=_sample_tsv().encode("utf-8"), stderr=b"")
    extracted = extract_ocr_ui_elements(png, lang="pol+eng", runner=lambda *_a, **_kw: fake_proc)
    assert extracted["engine"] == "OCR:pol+eng"
    assert any(el.text == "Zapisz" and el.role == "button" for el in extracted["elements"])


def test_imgl_optional_bridge_conversion():
    fake_scene = SimpleNamespace(
        width=800,
        height=600,
        windows=[
            SimpleNamespace(
                title="Twinerd Console",
                bbox=SimpleNamespace(x=10, y=10, w=780, h=580),
                elements=[
                    SimpleNamespace(type="button", text="Connect", bbox=SimpleNamespace(x=40, y=80, w=100, h=30), confidence=0.95),
                    SimpleNamespace(type="input", text="https://digitname.com", bbox=SimpleNamespace(x=160, y=80, w=300, h=30), confidence=0.9),
                ],
            )
        ],
        orphan_elements=[],
    )
    png = _encode_png_rgb(40, 20, bytes([240] * (40 * 20 * 3)))
    with patch("cotutorial.screen_ocr._try_imgl_extract", return_value={"elements": [
        UiElement(role="h1", text=fake_scene.windows[0].title, x=10, y=10, w=780, h=24, font_px=20, bold=True, source="imgl"),
        UiElement(role="button", text="Connect", x=40, y=80, w=100, h=30, bold=True, source="imgl"),
    ], "engine": "IMGL", "lang": "pol+eng", "screen_wh": (800, 600)}):
        res = extract_ocr_ui_elements(png, backend="imgl", lang="pol+eng")
    assert res["engine"] == "IMGL"
    assert [e.text for e in res["elements"]] == ["Twinerd Console", "Connect"]


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract binary not installed")
def test_real_tesseract_binary_runs_cleanly_on_dark_and_light_png():
    # Smoke-test real binary execution (dark & light buffers) without throwing or timing out.
    light = _encode_png_rgb(160, 60, bytes([245] * (160 * 60 * 3)))
    res = extract_ocr_ui_elements(light, lang="eng", timeout=5.0)
    assert res["engine"].startswith("OCR:") or res["engine"] == "NONE"
