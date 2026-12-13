"""Thin REUSE-011 facade delegating OCR/DOM semantic UI extraction and ASCII rendering to `twinerd-tui`."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from cotutorial import redact_secrets


def _ensure_twinerd_tui() -> Any:
    try:
        import twinerd_tui

        return twinerd_tui
    except ImportError:
        candidates: list[Path] = []
        configured = os.environ.get("TWINERD_TUI_SRC", "").strip()
        if configured:
            candidates.append(Path(configured).expanduser())
        for parent in Path(__file__).resolve().parents:
            candidates.append(parent / "twinerd" / "twinerd-tui" / "src")
        for candidate in candidates:
            if (candidate / "twinerd_tui" / "__init__.py").is_file():
                if str(candidate) not in sys.path:
                    sys.path.insert(0, str(candidate))
                import twinerd_tui

                return twinerd_tui
        raise ImportError(
            "cotutorial screen/graph preview requires the twinerd-tui package "
            "(install it or set TWINERD_TUI_SRC to its src directory)"
        )


_tui = _ensure_twinerd_tui()

from twinerd_tui.png import _encode_png_rgb  # noqa: E402,F401
from twinerd_tui.screen_ocr import (  # noqa: E402
    UiElement,
    fuse_dom_and_ocr_elements,
    merge_ocr_word_boxes,
    parse_tesseract_tsv,
    select_tesseract_lang,
)
from twinerd_tui.screen_ocr import (  # noqa: E402
    _try_imgl_extract as _tui_try_imgl_extract,
)
from twinerd_tui.semantic_render import render_semantic_screen  # noqa: E402


def _try_imgl_extract(png_bytes: bytes, *, lang: Optional[str]) -> Optional[Dict[str, Any]]:
    return _tui_try_imgl_extract(png_bytes, lang=lang, redactor=redact_secrets)


def normalize_ui_elements(
    raw_items: Optional[Sequence[Any]],
    *,
    screen_wh: Optional[Tuple[int, int]] = None,
) -> List[UiElement]:
    return _tui.normalize_ui_elements(raw_items, screen_wh=screen_wh, redactor=redact_secrets)


def classify_ocr_phrases(
    phrases: Sequence[Dict[str, Any]],
    *,
    img_w: int,
    img_h: int,
    decoded_rgb: Optional[Tuple[int, int, bytes]] = None,
) -> List[UiElement]:
    return _tui.classify_ocr_phrases(
        phrases,
        img_w=img_w,
        img_h=img_h,
        decoded_rgb=decoded_rgb,
        redactor=redact_secrets,
    )


def extract_ocr_ui_elements(
    png_bytes: bytes,
    *,
    lang: Optional[str] = None,
    backend: str = "auto",
    timeout: float = 3.5,
    screen_wh: Optional[Tuple[int, int]] = None,
    runner: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    return _tui.extract_ocr_ui_elements(
        png_bytes,
        lang=lang,
        backend=backend,
        timeout=timeout,
        screen_wh=screen_wh,
        runner=runner,
        redactor=redact_secrets,
        imgl_extractor=_try_imgl_extract,
    )


__all__ = [
    "UiElement",
    "_encode_png_rgb",
    "_try_imgl_extract",
    "classify_ocr_phrases",
    "extract_ocr_ui_elements",
    "fuse_dom_and_ocr_elements",
    "merge_ocr_word_boxes",
    "normalize_ui_elements",
    "parse_tesseract_tsv",
    "render_semantic_screen",
    "select_tesseract_lang",
]
