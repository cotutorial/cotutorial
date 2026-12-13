"""Semantic DOM + OCR UI extraction and spatial typographic ASCII page renderer for `--graph`.

Reuses design patterns from sibling workspace packages discovered via `semcod/search`:
- `twinerd/twinerd-vision` (`ocr.py`): zero-dependency `tesseract` CLI invocation + auto `pol+eng` lang selection.
- `tellmesh/uriocr` (`handlers.py`): word bounding box merging along text lines without fusing distinct tabs/buttons.
- `autogrammar/imgl` (`classify/gui_heuristics.py`, `detect/local.py`, `pipeline.py`): geometry + contrast + OCR classification into `button`, `input`, `label`, `tab`, `toolbar`, `text` (with optional `imgl` bridge).
- `fin-officer/vhtml` (`layout_analyzer.py`): document block hierarchy (`h1`, `h2`, `status`, `small`).
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import os
import re
import shutil
import statistics
import struct
import subprocess
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import zlib

from cotutorial import redact_secrets

_RESET = "\x1b[0m"
_BOLD = "\x1b[1m"
_DIM = "\x1b[2m"
_CYAN = "\x1b[36m"
_BWHITE = "\x1b[97m"
_YELLOW = "\x1b[33m"
_GREEN = "\x1b[32m"
_RED = "\x1b[31m"
_REV_CYAN = "\x1b[1;30;46m"
_BOLD_CYAN = "\x1b[1;36m"
_BOLD_GREEN = "\x1b[1;32m"
_BOLD_YELLOW = "\x1b[1;33m"
_BOLD_WHITE = "\x1b[1;97m"

_BUTTON_WORDS = frozenset({
    "ok",
    "zapisz",
    "szukaj",
    "dodaj",
    "usuń",
    "usun",
    "importuj",
    "eksportuj",
    "filtruj",
    "zaloguj",
    "wyloguj",
    "anuluj",
    "zamknij",
    "potwierdź",
    "potwierdz",
    "utwórz",
    "utworz",
    "edytuj",
    "save",
    "search",
    "add",
    "delete",
    "remove",
    "import",
    "export",
    "filter",
    "login",
    "logout",
    "sign in",
    "submit",
    "cancel",
    "close",
    "apply",
    "next",
    "back",
    "edit",
    "create",
    "refresh",
    "odśwież",
    "odswiez",
    "otwórz",
    "otworz",
    "sprawdź",
    "sprawdz",
    "wyślij",
    "wyslij",
})

_STATUS_KEYWORDS = (
    "zapisano",
    "zaimportowano",
    "dodano",
    "zaktualizowano",
    "cofnięto",
    "cofnieto",
    "sukces",
    "success",
    "passed",
    "rodo-pass",
    "rodo-fail",
    "błąd",
    "blad",
    "error",
    "failed",
    "warning",
    "uwaga",
)

_OCR_CACHE_MAX = 64
_OCR_CACHE: "OrderedDict[Tuple[str, str, str], Dict[str, Any]]" = OrderedDict()
_LANG_CACHE: Optional[set[str]] = None


@dataclass(frozen=True)
class UiElement:
    """Normalized semantic UI element positioned inside a browser/desktop viewport."""

    role: str
    text: str
    x: int
    y: int
    w: int
    h: int
    font_px: float = 14.0
    bold: bool = False
    active: bool = False
    confidence: float = 1.0
    source: str = "dom"


def _clip_plain(text: str, max_len: int) -> str:
    if max_len <= 0:
        return ""
    if len(text) <= max_len:
        return text
    if max_len == 1:
        return text[:1]
    return text[: max_len - 1] + "…"


def _clean_text(raw: Any, *, max_len: int = 120) -> str:
    text = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not text:
        return ""
    return _clip_plain(redact_secrets(text), max_len)


def normalize_ui_elements(
    raw_items: Optional[Sequence[Any]],
    *,
    screen_wh: Optional[Tuple[int, int]] = None,
) -> List[UiElement]:
    """Convert raw DOM/adapter dicts or `UiElement` instances into sorted, secret-redacted `UiElement`s."""
    if not raw_items:
        return []
    sw, sh = screen_wh or (1280, 800)
    out: List[UiElement] = []
    for item in raw_items:
        if isinstance(item, UiElement):
            cleaned = _clean_text(item.text)
            if cleaned:
                out.append(
                    UiElement(
                        role=item.role,
                        text=cleaned,
                        x=int(item.x),
                        y=int(item.y),
                        w=max(1, int(item.w)),
                        h=max(1, int(item.h)),
                        font_px=float(item.font_px),
                        bold=bool(item.bold),
                        active=bool(item.active),
                        confidence=float(item.confidence),
                        source=str(item.source or "dom"),
                    )
                )
            continue
        if not isinstance(item, dict):
            continue
        text = _clean_text(item.get("text") or item.get("label") or item.get("title") or "")
        if not text:
            continue
        role = str(item.get("role") or "text").strip().lower()
        x = int(round(float(item.get("x") or 0)))
        y = int(round(float(item.get("y") or 0)))
        w = max(1, int(round(float(item.get("w") or item.get("width") or 40))))
        h = max(1, int(round(float(item.get("h") or item.get("height") or 16))))
        if x + w < 0 or y + h < 0 or x > sw * 1.5 or y > sh * 1.5:
            continue
        font_px = float(item.get("font_px") or h or 14.0)
        bold = bool(item.get("bold", role in ("h1", "h2", "button", "status")))
        active = bool(item.get("active", False))
        conf = float(item.get("confidence", 1.0))
        source = str(item.get("source") or "dom")
        out.append(
            UiElement(
                role=role,
                text=text,
                x=max(0, x),
                y=max(0, y),
                w=w,
                h=h,
                font_px=font_px,
                bold=bold,
                active=active,
                confidence=conf,
                source=source,
            )
        )
    out.sort(key=lambda el: (el.y // 12, el.x, -el.font_px))
    return out


# ---------------------------------------------------------------------------
# Pure-stdlib PNG helpers for fast OCR downscaling & contrast inspection
# ---------------------------------------------------------------------------


def _encode_png_rgb(width: int, height: int, rgb: bytes) -> bytes:
    """Encode tight RGB24 buffer into a fast PNG byte stream using stdlib only."""

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    stride = width * 3
    raw_rows = bytearray((stride + 1) * height)
    for y in range(height):
        dst_off = y * (stride + 1)
        src_off = y * stride
        raw_rows[dst_off] = 0
        raw_rows[dst_off + 1 : dst_off + 1 + stride] = rgb[src_off : src_off + stride]
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), 1)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _downsample_rgb(src_w: int, src_h: int, rgb: bytes, *, max_w: int = 1024) -> Tuple[int, int, bytes]:
    if src_w <= max_w:
        return src_w, src_h, rgb
    scale = max_w / float(src_w)
    dst_w = max(32, int(round(src_w * scale)))
    dst_h = max(32, int(round(src_h * scale)))
    out = bytearray(dst_w * dst_h * 3)
    for dy in range(dst_h):
        sy = min(src_h - 1, int((dy + 0.5) / dst_h * src_h))
        src_row = sy * src_w * 3
        dst_row = dy * dst_w * 3
        for dx in range(dst_w):
            sx = min(src_w - 1, int((dx + 0.5) / dst_w * src_w))
            si = src_row + sx * 3
            di = dst_row + dx * 3
            out[di] = rgb[si]
            out[di + 1] = rgb[si + 1]
            out[di + 2] = rgb[si + 2]
    return dst_w, dst_h, bytes(out)


def _mean_luma(width: int, height: int, rgb: bytes) -> float:
    if width <= 0 or height <= 0 or len(rgb) < width * height * 3:
        return 255.0
    step_y = max(1, height // 40)
    step_x = max(1, width // 40)
    total = 0.0
    samples = 0
    for y in range(0, height, step_y):
        row = y * width * 3
        for x in range(0, width, step_x):
            off = row + x * 3
            total += 0.299 * rgb[off] + 0.587 * rgb[off + 1] + 0.114 * rgb[off + 2]
            samples += 1
    return total / max(1, samples)


def _prepare_ocr_png(png_bytes: bytes) -> Tuple[bytes, int, int, float, Optional[Tuple[int, int, bytes]]]:
    """Return `(png_for_tesseract, orig_w, orig_h, scale_back, decoded_rgb_or_none)`."""
    from cotutorial.graph_view import _decode_png_rgb

    decoded = _decode_png_rgb(png_bytes)
    if decoded is None:
        return png_bytes, 0, 0, 1.0, None
    orig_w, orig_h, orig_rgb = decoded
    dw, dh, drgb = _downsample_rgb(orig_w, orig_h, orig_rgb, max_w=1024)
    scale_back = orig_w / float(max(1, dw))
    dark = _mean_luma(dw, dh, drgb) < 110.0
    if not dark and dw == orig_w and dh == orig_h:
        return png_bytes, orig_w, orig_h, 1.0, decoded
    ocr_rgb = bytes(255 - b for b in drgb) if dark else drgb
    return _encode_png_rgb(dw, dh, ocr_rgb), orig_w, orig_h, scale_back, decoded


# ---------------------------------------------------------------------------
# Tesseract language selection & TSV word/line extraction (twinerd-vision + uriocr)
# ---------------------------------------------------------------------------


def select_tesseract_lang(requested: Optional[str] = None, *, available: Optional[set[str]] = None) -> str:
    """Pick optimal Tesseract language pack (`pol+eng` when installed, else `eng`)."""
    global _LANG_CACHE
    langs = available
    if langs is None:
        if _LANG_CACHE is None:
            try:
                proc = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=3, check=False)
                parsed = {ln.strip() for ln in proc.stdout.splitlines()[1:] if ln.strip()}
                _LANG_CACHE = parsed or {"eng"}
            except Exception:
                _LANG_CACHE = {"eng"}
        langs = _LANG_CACHE

    if requested:
        parts = [p.strip() for p in requested.split("+") if p.strip() and p.strip() in langs]
        if parts:
            return "+".join(parts)
    if "pol" in langs and "eng" in langs:
        return "pol+eng"
    if "eng" in langs:
        return "eng"
    return next(iter(sorted(langs))) if langs else "eng"


def parse_tesseract_tsv(tsv_text: str, *, min_conf: float = 35.0, scale: float = 1.0) -> List[Dict[str, Any]]:
    """Parse Tesseract TSV word rows (`level == 5`) into cleaned, scaled word boxes."""
    words: List[Dict[str, Any]] = []
    lines = (tsv_text or "").splitlines()
    for row in lines[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5":
            continue
        text = cols[11].strip()
        if not text:
            continue
        try:
            conf = float(cols[10])
            block = int(cols[2])
            par = int(cols[3])
            line_no = int(cols[4])
            x = int(round(int(cols[6]) * scale))
            y = int(round(int(cols[7]) * scale))
            w = max(1, int(round(int(cols[8]) * scale)))
            h = max(1, int(round(int(cols[9]) * scale)))
        except (ValueError, TypeError):
            continue
        if conf < min_conf:
            continue
        words.append(
            {
                "text": text,
                "x": x,
                "y": y,
                "w": w,
                "h": h,
                "conf": conf / 100.0,
                "line_key": (block, par, line_no),
            }
        )
    return words


def merge_ocr_word_boxes(words: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge adjacent words on the same visual line while preserving separate tabs/buttons."""
    if not words:
        return []
    ordered = sorted(words, key=lambda b: (b.get("line_key", (0, 0, b["y"] // 10)), b["y"] // 10, b["x"]))
    merged: List[Dict[str, Any]] = []
    cur = dict(ordered[0])
    for nxt in ordered[1:]:
        same_line_key = cur.get("line_key") == nxt.get("line_key")
        max_h = max(int(cur.get("h", 1)), int(nxt.get("h", 1)))
        same_y = abs(int(nxt["y"]) - int(cur["y"])) <= max(6, int(0.6 * max_h))
        gap_x = int(nxt["x"]) - (int(cur["x"]) + int(cur["w"]))
        gap_limit = max(12, int(1.65 * max_h))
        if (same_line_key or same_y) and -4 <= gap_x <= gap_limit:
            cur["text"] = f"{cur['text']} {nxt['text']}".strip()
            right = max(int(cur["x"]) + int(cur["w"]), int(nxt["x"]) + int(nxt["w"]))
            bottom = max(int(cur["y"]) + int(cur["h"]), int(nxt["y"]) + int(nxt["h"]))
            cur["x"] = min(int(cur["x"]), int(nxt["x"]))
            cur["y"] = min(int(cur["y"]), int(nxt["y"]))
            cur["w"] = right - int(cur["x"])
            cur["h"] = bottom - int(cur["y"])
            cur["conf"] = min(float(cur.get("conf", 1.0)), float(nxt.get("conf", 1.0)))
        else:
            merged.append(cur)
            cur = dict(nxt)
    merged.append(cur)
    return merged


def _has_contrasting_box(
    decoded: Optional[Tuple[int, int, bytes]],
    *,
    x: int,
    y: int,
    w: int,
    h: int,
    threshold: float = 28.0,
) -> bool:
    """Detect whether a phrase sits inside a contrasting button pill or bordered input frame."""
    if decoded is None:
        return False
    img_w, img_h, rgb = decoded
    if img_w <= 4 or img_h <= 4 or len(rgb) < img_w * img_h * 3:
        return False

    def _px(px: int, py: int) -> Tuple[int, int, int]:
        cx = max(0, min(img_w - 1, px))
        cy = max(0, min(img_h - 1, py))
        off = (cy * img_w + cx) * 3
        return rgb[off], rgb[off + 1], rgb[off + 2]

    outer_pts = [
        (x - max(6, h // 2), y + h // 2),
        (x + w + max(6, h // 2), y + h // 2),
        (x + w // 2, y - max(6, h // 2)),
        (x + w // 2, y + h + max(6, h // 2)),
    ]
    edge_pts = [
        (x - 2, y + h // 2),
        (x + w + 2, y + h // 2),
        (x + w // 2, max(0, y - 2)),
        (x + w // 2, min(img_h - 1, y + h + 2)),
    ]
    outer_rgb = [_px(px, py) for px, py in outer_pts]
    edge_rgb = [_px(px, py) for px, py in edge_pts]
    diffs = [sum(abs(a - b) for a, b in zip(o, e)) for o, e in zip(outer_rgb, edge_rgb)]
    return (sum(diffs) / max(1, len(diffs))) >= threshold


def classify_ocr_phrases(
    phrases: Sequence[Dict[str, Any]],
    *,
    img_w: int,
    img_h: int,
    decoded_rgb: Optional[Tuple[int, int, bytes]] = None,
) -> List[UiElement]:
    """Classify merged OCR phrases into semantic UI roles (`h1`, `h2`, `tab`, `button`, `input`, `status`, ...)."""
    clean_items: List[Dict[str, Any]] = []
    for item in phrases:
        txt = _clean_text(item.get("text"))
        if not txt:
            continue
        if len(txt) == 1 and txt not in "+×✓✗!":
            continue
        clean_items.append({**item, "text": txt})
    if not clean_items:
        return []

    heights = [max(6, int(it.get("h") or 12)) for it in clean_items]
    median_h = statistics.median(heights) if heights else 14.0
    eff_w = max(1, img_w)
    eff_h = max(1, img_h)

    top_band_count = sum(1 for it in clean_items if int(it["y"]) < eff_h * 0.16 and len(it["text"].split()) <= 3)

    elements: List[UiElement] = []
    for it in clean_items:
        txt = str(it["text"])
        low = txt.lower().strip("[]():.,!?")
        words = txt.split()
        x, y, w, h = int(it["x"]), int(it["y"]), max(1, int(it["w"])), max(1, int(it["h"]))
        conf = float(it.get("conf", 0.9))
        contrasting = _has_contrasting_box(decoded_rgb, x=x, y=y, w=w, h=h)

        role = "text"
        bold = False
        active = False

        if any(kw in low for kw in _STATUS_KEYWORDS):
            role = "status"
            bold = True
        elif h >= median_h * 1.55 or (y < eff_h * 0.22 and h >= median_h * 1.38 and len(words) <= 8):
            role = "h1"
            bold = True
        elif h >= median_h * 1.22 and len(words) <= 9:
            role = "h2"
            bold = True
        elif top_band_count >= 2 and y < eff_h * 0.16 and len(words) <= 3 and len(txt) <= 24:
            role = "tab"
            active = contrasting
        elif (
            len(words) <= 4
            and len(txt) <= 28
            and (low in _BUTTON_WORDS or any(w0 in _BUTTON_WORDS for w0 in low.split()[:2]) or contrasting)
        ):
            if txt.endswith(":") and not contrasting:
                role = "label"
            elif low.startswith(("http://", "https://")) or ".com" in low or ".pl" in low:
                role = "link"
            else:
                role = "button"
                bold = True
        elif txt.endswith(":") and len(words) <= 4:
            role = "label"
            bold = True
        elif contrasting and w > h * 5 and len(txt) <= 48:
            role = "input"
        elif low.startswith(("http://", "https://")):
            role = "link"
        elif h < median_h * 0.85:
            role = "small"

        elements.append(
            UiElement(
                role=role,
                text=txt,
                x=x,
                y=y,
                w=w,
                h=h,
                font_px=float(h),
                bold=bold,
                active=active,
                confidence=conf,
                source="ocr",
            )
        )
    return elements


def _try_imgl_extract(png_bytes: bytes, *, lang: Optional[str]) -> Optional[Dict[str, Any]]:
    """Optional bridge to `autogrammar/imgl` when installed in the runtime environment."""
    try:
        from imgl.pipeline import analyze as imgl_analyze  # type: ignore[import-not-found]
    except Exception:
        return None
    try:
        scene = imgl_analyze(png_bytes, lang=lang)
    except Exception:
        return None

    elements: List[UiElement] = []
    role_map = {
        "button": "button",
        "icon_button": "button",
        "input": "input",
        "label": "label",
        "toolbar": "tab",
        "text": "text",
    }
    for win in getattr(scene, "windows", []) or []:
        title = _clean_text(getattr(win, "title", ""))
        wb = getattr(win, "bbox", None)
        if title and wb is not None:
            elements.append(UiElement(role="h1", text=title, x=int(wb.x), y=int(wb.y), w=int(wb.w), h=24, font_px=20.0, bold=True, source="imgl"))
        for el in getattr(win, "elements", []) or []:
            txt = _clean_text(getattr(el, "text", ""))
            eb = getattr(el, "bbox", None)
            if txt and eb is not None:
                elements.append(
                    UiElement(
                        role=role_map.get(str(getattr(el, "type", "text")), "text"),
                        text=txt,
                        x=int(eb.x),
                        y=int(eb.y),
                        w=max(1, int(eb.w)),
                        h=max(1, int(eb.h)),
                        font_px=float(max(10, int(eb.h))),
                        bold=(getattr(el, "type", "") in ("button", "icon_button")),
                        confidence=float(getattr(el, "confidence", 0.9)),
                        source="imgl",
                    )
                )
    for el in getattr(scene, "orphan_elements", []) or []:
        txt = _clean_text(getattr(el, "text", ""))
        eb = getattr(el, "bbox", None)
        if txt and eb is not None:
            elements.append(
                UiElement(
                    role=role_map.get(str(getattr(el, "type", "text")), "text"),
                    text=txt,
                    x=int(eb.x),
                    y=int(eb.y),
                    w=max(1, int(eb.w)),
                    h=max(1, int(eb.h)),
                    font_px=float(max(10, int(eb.h))),
                    confidence=float(getattr(el, "confidence", 0.9)),
                    source="imgl",
                )
            )
    if not elements:
        return None
    return {
        "elements": elements,
        "engine": "IMGL",
        "lang": lang or "auto",
        "screen_wh": (int(getattr(scene, "width", 1280)), int(getattr(scene, "height", 800))),
    }


def extract_ocr_ui_elements(
    png_bytes: bytes,
    *,
    lang: Optional[str] = None,
    backend: str = "auto",
    timeout: float = 3.5,
    screen_wh: Optional[Tuple[int, int]] = None,
    runner: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """Extract semantic UI elements from PNG bytes using `imgl` (optional) or system `tesseract` TSV."""
    if not isinstance(png_bytes, (bytes, bytearray)) or not png_bytes:
        return {"elements": [], "engine": "NONE", "lang": "", "screen_wh": screen_wh}

    raw = bytes(png_bytes)
    eff_backend = (backend or os.environ.get("COTUTORIAL_OCR_BACKEND") or "auto").strip().lower()
    chosen_lang = select_tesseract_lang(lang) if runner is None else (lang or "pol+eng")
    cache_key = (hashlib.sha256(raw).hexdigest()[:20], eff_backend, chosen_lang)
    if runner is None and cache_key in _OCR_CACHE:
        _OCR_CACHE.move_to_end(cache_key)
        return _OCR_CACHE[cache_key]

    result: Optional[Dict[str, Any]] = None
    if eff_backend == "imgl" or (eff_backend == "auto" and os.environ.get("COTUTORIAL_OCR_BACKEND") == "imgl"):
        result = _try_imgl_extract(raw, lang=chosen_lang)

    if result is None:
        if runner is None and shutil.which("tesseract") is None:
            return {"elements": [], "engine": "NONE", "lang": "", "screen_wh": screen_wh}
        ocr_png, orig_w, orig_h, scale_back, decoded = _prepare_ocr_png(raw)
        call = runner or subprocess.run
        try:
            proc = call(
                ["tesseract", "stdin", "stdout", "--oem", "1", "--psm", "11", "-l", chosen_lang, "tsv"],
                input=ocr_png,
                capture_output=True,
                timeout=timeout,
                check=False,
                env={**os.environ, "OMP_THREAD_LIMIT": "1"},
            )
        except Exception:
            proc = None

        if proc is not None and getattr(proc, "returncode", 1) == 0:
            tsv_out = proc.stdout.decode("utf-8", errors="replace") if isinstance(proc.stdout, (bytes, bytearray)) else str(proc.stdout or "")
            words = parse_tesseract_tsv(tsv_out, scale=scale_back)
            phrases = merge_ocr_word_boxes(words)
            eff_wh = screen_wh or ((orig_w, orig_h) if orig_w > 0 and orig_h > 0 else (1280, 800))
            elements = classify_ocr_phrases(
                phrases,
                img_w=eff_wh[0],
                img_h=eff_wh[1],
                decoded_rgb=decoded,
            )
            result = {
                "elements": elements,
                "engine": f"OCR:{chosen_lang}",
                "lang": chosen_lang,
                "screen_wh": eff_wh,
            }
        else:
            result = {"elements": [], "engine": "NONE", "lang": chosen_lang, "screen_wh": screen_wh}

    if runner is None:
        _OCR_CACHE[cache_key] = result
        if len(_OCR_CACHE) > _OCR_CACHE_MAX:
            _OCR_CACHE.popitem(last=False)
    return result


# ---------------------------------------------------------------------------
# DOM + OCR fusion & spatial typographic ASCII page compositor
# ---------------------------------------------------------------------------


def _bbox_iou(a: UiElement, b: UiElement) -> float:
    ix0 = max(a.x, b.x)
    iy0 = max(a.y, b.y)
    ix1 = min(a.x + a.w, b.x + b.w)
    iy1 = min(a.y + a.h, b.y + b.h)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    area_a = max(1, a.w * a.h)
    area_b = max(1, b.w * b.h)
    return inter / max(1, area_a + area_b - inter)


def fuse_dom_and_ocr_elements(
    dom_elements: Sequence[UiElement],
    ocr_elements: Sequence[UiElement],
) -> List[UiElement]:
    """Merge DOM elements (preferred) with non-overlapping OCR elements for canvas/iframe coverage."""
    fused = list(dom_elements)
    for oel in ocr_elements:
        cx = oel.x + oel.w / 2.0
        cy = oel.y + oel.h / 2.0
        overlaps = False
        for delm in fused:
            inside = delm.x <= cx <= delm.x + delm.w and delm.y <= cy <= delm.y + delm.h
            if inside or _bbox_iou(delm, oel) > 0.25:
                overlaps = True
                break
        if not overlaps:
            fused.append(oel)
    fused.sort(key=lambda el: (el.y // 12, el.x, -el.font_px))
    return fused


def _element_is_targeted(el: UiElement, *, active_selector: str, active_contains: str) -> bool:
    if el.active:
        return True
    low_t = el.text.lower()
    if active_contains and active_contains.lower() in low_t:
        return True
    if active_selector:
        sel_low = active_selector.lower()
        for token in re.findall(r"[a-z0-9_-]{3,}", sel_low):
            if token in ("btn", "button", "input", "form", "div", "span", "data", "tab"):
                continue
            if token in low_t:
                return True
    return False


def _format_widget(
    el: UiElement,
    *,
    max_width: int,
    targeted: bool,
) -> Tuple[str, str, bool]:
    """Return `(plain_text, ansi_prefix, wants_underline)` representing the UI widget."""
    role = el.role
    txt = el.text
    is_err = any(w in txt.lower() for w in ("fail", "błąd", "blad", "error"))

    if role == "h1":
        label = txt.upper() if len(txt) <= 38 else txt
        plain = _clip_plain(label, max_width)
        return plain, _BOLD_WHITE, True
    if role == "h2":
        plain = _clip_plain(f"▸ {txt}", max_width)
        return plain, _BOLD_CYAN, False
    if role == "tab":
        if el.active or targeted:
            plain = _clip_plain(f"▐● {txt}▌", max_width)
            return plain, _REV_CYAN, False
        plain = _clip_plain(f"({txt})", max_width)
        return plain, _DIM, False
    if role == "button":
        inner = _clip_plain(txt, max(3, max_width - 5))
        if targeted:
            return f"[▶ {inner}]", _BOLD_GREEN, False
        return f"[{inner}]", _BOLD_YELLOW, False
    if role in ("input", "select"):
        glyph = "▼" if role == "select" else "✎"
        inner = _clip_plain(txt, max(4, max_width - 5))
        style = _BOLD_CYAN if targeted else _CYAN
        return f"[{glyph} {inner}]", style, False
    if role == "status":
        glyph = "✗" if is_err else "✓"
        style = _RED if is_err else _GREEN
        plain = _clip_plain(f"{glyph} {txt}", max_width)
        return plain, style, False
    if role == "link":
        plain = _clip_plain(f"↗ {txt}", max_width)
        return plain, _CYAN, False
    if role == "label":
        plain = _clip_plain(txt, max_width)
        return plain, _BOLD, False
    if role == "small":
        plain = _clip_plain(txt, max_width)
        return plain, _DIM, False
    plain = _clip_plain(txt, max_width)
    return plain, "", False


def _map_y_bands(elements: Sequence[UiElement], *, rows: int, screen_h: int) -> List[int]:
    """Map element pixel Y into terminal row indices, blending rank + proportionality to avoid voids/piling."""
    if not elements:
        return []
    band_groups: List[List[int]] = []
    band_ys: List[int] = []
    tol = max(10, int(screen_h * 0.018))
    for idx, el in enumerate(elements):
        if band_ys and abs(el.y - band_ys[-1]) <= tol:
            band_groups[-1].append(idx)
        else:
            band_ys.append(el.y)
            band_groups.append([idx])

    row_of = [0] * len(elements)
    n_bands = len(band_groups)
    min_y = min(band_ys)
    max_y = max(band_ys)
    span_y = max(1, max_y - min_y)

    prev_row = -1
    for b_idx, member_indices in enumerate(band_groups):
        if n_bands > 1:
            prop = (band_ys[b_idx] - min_y) / span_y
            rank = b_idx / (n_bands - 1)
            blended = 0.55 * prop + 0.45 * rank
        else:
            blended = band_ys[b_idx] / max(1, screen_h)
        target_r = int(round(blended * max(0, rows - 1)))
        if rows >= n_bands:
            target_r = max(prev_row + 1, min(rows - (n_bands - b_idx), target_r))
        else:
            target_r = max(0, min(rows - 1, target_r))
        prev_row = target_r
        for m_idx in member_indices:
            row_of[m_idx] = target_r
    return row_of


def render_semantic_screen(
    elements: Sequence[UiElement],
    *,
    cols: int,
    rows: int,
    screen_wh: Optional[Tuple[int, int]] = None,
    active_selector: str = "",
    active_contains: str = "",
    cursor_xy: Optional[Tuple[int, int]] = None,
    use_ansi: bool = False,
) -> List[str]:
    """Render semantic UI elements proportionally inside a collision-free `rows x cols` ASCII canvas."""
    w = max(12, cols)
    h = max(3, rows)
    if not elements:
        return []

    ref_w, ref_h = screen_wh or (
        max(el.x + el.w for el in elements),
        max(el.y + el.h for el in elements),
    )
    ref_w = max(1, int(ref_w))
    ref_h = max(1, int(ref_h))

    grid_ch: List[List[str]] = [[" "] * w for _ in range(h)]
    grid_st: List[List[str]] = [[""] * w for _ in range(h)]
    row_assign = _map_y_bands(elements, rows=h, screen_h=ref_h)
    used_band_rows = set(row_assign)
    underline_rows: set[int] = set()

    def _can_place(r: int, c: int, length: int) -> bool:
        if r < 0 or r >= h or c < 0 or c + length > w:
            return False
        if r in underline_rows:
            return False
        if c > 0 and grid_ch[r][c - 1] != " ":
            return False
        if c + length < w and grid_ch[r][c + length] != " ":
            return False
        return all(grid_ch[r][cc] == " " for cc in range(c, c + length))

    def _write(r: int, c: int, plain: str, style: str) -> None:
        for i, ch in enumerate(plain):
            grid_ch[r][c + i] = ch
            grid_st[r][c + i] = style

    for idx, el in enumerate(elements):
        targeted = _element_is_targeted(el, active_selector=active_selector, active_contains=active_contains)
        ideal_c = max(0, min(w - 4, int(round((el.x / ref_w) * max(1, w - 2)))))
        max_avail = max(4, w - ideal_c)
        plain, style, wants_rule = _format_widget(el, max_width=max_avail, targeted=targeted)
        if not plain:
            continue

        target_r = row_assign[idx]
        while target_r in underline_rows and target_r + 1 < h:
            target_r += 1
        placed_r: Optional[int] = None
        placed_c: Optional[int] = None

        # Prefer ideal column at target row; fall back to sliding right or nudging vertically.
        for dr in (0, 1, -1, 2):
            rr = target_r + dr
            if rr < 0 or rr >= h or rr in underline_rows:
                continue
            c_try = ideal_c
            if c_try + len(plain) > w:
                c_try = max(0, w - len(plain))
            for scan_c in range(c_try, max(c_try + 1, w - len(plain) + 1)):
                if _can_place(rr, scan_c, len(plain)):
                    placed_r, placed_c = rr, scan_c
                    break
            if placed_r is not None:
                break
            if dr == 0:
                for scan_c in range(max(0, c_try - 1), -1, -1):
                    if _can_place(rr, scan_c, len(plain)):
                        placed_r, placed_c = rr, scan_c
                        break
                if placed_r is not None:
                    break

        # If row has a narrower right-hand slot left on the same visual line, clip gracefully rather than dropping.
        if placed_r is None and 0 <= target_r < h and target_r not in underline_rows:
            last_busy = -1
            for cc in range(w - 1, -1, -1):
                if grid_ch[target_r][cc] != " ":
                    last_busy = cc
                    break
            avail_c = last_busy + 2 if last_busy >= 0 else 0
            avail_w = w - avail_c
            if avail_w >= 8:
                clipped, style, wants_rule = _format_widget(el, max_width=avail_w, targeted=targeted)
                if clipped and _can_place(target_r, avail_c, len(clipped)):
                    placed_r, placed_c, plain = target_r, avail_c, clipped

        if placed_r is None or placed_c is None:
            continue
        _write(placed_r, placed_c, plain, style)

        if wants_rule and placed_r + 1 < h - 1 and (placed_r + 1) not in used_band_rows:
            rule_len = min(len(plain), w - placed_c)
            if all(grid_ch[placed_r + 1][cc] == " " for cc in range(placed_c, placed_c + rule_len)):
                _write(placed_r + 1, placed_c, "━" * rule_len, _DIM)
                underline_rows.add(placed_r + 1)

    if cursor_xy is not None:
        cx, cy = cursor_xy
        gc = max(0, min(w - 1, int(round((cx / ref_w) * max(1, w - 1)))))
        gr = max(0, min(h - 1, int(round((cy / ref_h) * max(1, h - 1)))))
        if grid_ch[gr][gc] == " ":
            grid_ch[gr][gc] = "⌖"
            grid_st[gr][gc] = _BOLD_YELLOW

    out: List[str] = []
    for r in range(h):
        if not use_ansi:
            out.append("".join(grid_ch[r]))
            continue
        parts: List[str] = []
        active_st = ""
        for c in range(w):
            st = grid_st[r][c]
            ch = grid_ch[r][c]
            if st != active_st:
                if active_st:
                    parts.append(_RESET)
                if st:
                    parts.append(st)
                active_st = st
            parts.append(ch)
        if active_st:
            parts.append(_RESET)
        out.append("".join(parts))
    return out
