"""Cotutorial — Rust cdylib C ABI v1 loader, sorust verification, and public library API."""

from __future__ import annotations

import ctypes
import hashlib
import importlib
import importlib.metadata
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Tuple


def _resolve_version() -> str:
    try:
        return importlib.metadata.version("cotutorial")
    except Exception:
        return "0.2.0"


__version__ = _resolve_version()
_PACKAGE_DIR = Path(__file__).resolve().parent


class NativeArtifactError(RuntimeError):
    """Raised when compiled Cython or Rust .so artifacts fail ABI or SHA-256 verification."""


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _verify_sorust_manifest(package_dir: Path) -> Dict[str, Any]:
    manifest_path = package_dir / "sorust-artifacts.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise NativeArtifactError("sorust-artifacts.json missing or symlinked")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema") not in ("sorust.artifacts/v1", "sorust.artifacts/v2") or manifest.get("abi_version") != 1:
        raise NativeArtifactError("unsupported sorust artifact manifest schema or ABI")

    for entry in [*(manifest.get("artifacts") or []), *(manifest.get("headers") or []), *(manifest.get("resources") or [])]:
        rel = Path(str(entry.get("path", "")))
        if rel.is_absolute() or ".." in rel.parts:
            raise NativeArtifactError(f"unsafe artifact path: {rel}")
        target = package_dir / rel
        if target.is_symlink() or not target.is_file():
            raise NativeArtifactError(f"missing native artifact: {rel}")
        if _sha256_file(target) != entry.get("sha256"):
            raise NativeArtifactError(f"SHA-256 mismatch for artifact: {rel}")
    return manifest


def _find_source_rust_so() -> Path | None:
    repo_root = _PACKAGE_DIR.parent.parent
    candidates = [
        _PACKAGE_DIR / "_native" / "libcotutorial_kernel.so",
        repo_root / "crates" / "cotutorial-kernel" / "target" / "release" / "libcotutorial_kernel.so",
    ]
    for path in candidates:
        if path.is_file() and not path.is_symlink():
            return path
    return None


def verify_native_artifacts() -> Dict[str, Any]:
    """Verify packaged sorust artifacts (or source-checkout Rust cdylib in dev mode)."""
    manifest_path = _PACKAGE_DIR / "sorust-artifacts.json"
    if manifest_path.exists():
        manifest = _verify_sorust_manifest(_PACKAGE_DIR)
        compiled_mod = importlib.import_module("cotutorial._compiled")
        mod_file = Path(getattr(compiled_mod, "__file__", "")).resolve()
        if mod_file.suffix != ".so":
            raise NativeArtifactError(f"expected compiled .so for cotutorial._compiled, got {mod_file.name}")
        rust_rel = next(a["path"] for a in manifest["artifacts"] if a.get("kind") == "rust-cdylib")
        rust_path = _PACKAGE_DIR / rust_rel
        return {
            "mode": "sorust-wheel",
            "schema": manifest["schema"],
            "abi_version": manifest["abi_version"],
            "rust_library": str(rust_path),
            "rust_sha256": _sha256_file(rust_path),
            "compiled_python": str(mod_file),
            "compiled_sha256": _sha256_file(mod_file),
        }

    rust_so = _find_source_rust_so()
    if rust_so is None:
        raise NativeArtifactError(
            "No sorust-artifacts.json or compiled libcotutorial_kernel.so found. "
            "Build wheel with `python -m build` or build Rust kernel with "
            "`cargo build --release --locked` in crates/cotutorial-kernel. "
            "Tests import cotutorial from src/, so under pytest the in-tree kernel is the one that counts."
        )
    if os.environ.get("COTUTORIAL_REQUIRE_WHEEL_ARTIFACTS") == "1":
        raise NativeArtifactError("sorust-artifacts.json required when COTUTORIAL_REQUIRE_WHEEL_ARTIFACTS=1")
    return {
        "mode": "source-dev",
        "schema": "source-dev",
        "abi_version": 1,
        "rust_library": str(rust_so),
        "rust_sha256": _sha256_file(rust_so),
        "compiled_python": str(_PACKAGE_DIR / "_compiled.py"),
        "compiled_sha256": _sha256_file(_PACKAGE_DIR / "_compiled.py"),
    }


@lru_cache(maxsize=1)
def _load_kernel() -> ctypes.CDLL:
    info = verify_native_artifacts()
    lib = ctypes.CDLL(info["rust_library"])
    lib.cotutorial_kernel_abi_version.argtypes = []
    lib.cotutorial_kernel_abi_version.restype = ctypes.c_uint32
    lib.cotutorial_hash_canonical_v1.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p]
    lib.cotutorial_hash_canonical_v1.restype = ctypes.c_int32
    lib.cotutorial_redact_secrets_v1.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
    ]
    lib.cotutorial_redact_secrets_v1.restype = ctypes.c_int32
    lib.cotutorial_validate_dag_v1.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
    ]
    lib.cotutorial_validate_dag_v1.restype = ctypes.c_int32
    lib.cotutorial_match_intent_v1.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_uint32),
    ]
    lib.cotutorial_match_intent_v1.restype = ctypes.c_int32
    if hasattr(lib, "cotutorial_detect_negation_v1"):
        lib.cotutorial_detect_negation_v1.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_int32)]
        lib.cotutorial_detect_negation_v1.restype = ctypes.c_int32
    if hasattr(lib, "cotutorial_extract_slots_v1"):
        lib.cotutorial_extract_slots_v1.argtypes = [
            ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
        ]
        lib.cotutorial_extract_slots_v1.restype = ctypes.c_int32
    ver = int(lib.cotutorial_kernel_abi_version())
    if ver != 1:
        raise NativeArtifactError(f"Unsupported Rust kernel ABI version: {ver}")
    return lib


def abi_version() -> int:
    return int(_load_kernel().cotutorial_kernel_abi_version())


def sha256_canonical(data: bytes) -> str:
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("data must be bytes-like")
    raw = bytes(data)
    out = ctypes.create_string_buffer(64)
    rc = _load_kernel().cotutorial_hash_canonical_v1(raw, len(raw), out)
    if rc != 0:
        raise NativeArtifactError(f"cotutorial_hash_canonical_v1 failed with rc={rc}")
    return out.raw.decode("ascii")


def _call_buf_fn(fn: Any, raw: bytes, initial_cap: int = 4096) -> bytes:
    cap = max(initial_cap, len(raw) + 512)
    for _ in range(4):
        buf = ctypes.create_string_buffer(cap)
        out_len = ctypes.c_size_t(0)
        rc = fn(raw, len(raw), buf, cap, ctypes.byref(out_len))
        if rc == 0:
            return buf.raw[: out_len.value]
        if rc == 2:
            cap = max(out_len.value + 64, cap * 2)
            continue
        if rc == 3:
            raise ValueError("Invalid or cyclic tutorial step DAG")
        raise NativeArtifactError(f"Native kernel call failed with rc={rc}")
    raise NativeArtifactError("Native buffer reallocation exhausted")


def redact_secrets(text: str) -> str:
    if not isinstance(text, str):
        raise TypeError("text must be str")
    raw = text.encode("utf-8")
    out = _call_buf_fn(_load_kernel().cotutorial_redact_secrets_v1, raw, initial_cap=max(4096, len(raw) * 2))
    return out.decode("utf-8")


def validate_dag(steps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not isinstance(steps, list) or not steps:
        raise ValueError("steps must be a non-empty list")
    lines: List[str] = []
    for step in steps:
        sid = str(step.get("id", "")).strip()
        actor = str(step.get("actor", "machine")).strip()
        status = str(step.get("status", "pending")).strip()
        deps = ",".join(str(d).strip() for d in (step.get("depends_on") or []) if str(d).strip())
        lines.append(f"{sid}\t{actor}\t{status}\t{deps}")
    raw = ("\n".join(lines) + "\n").encode("utf-8")
    out = _call_buf_fn(_load_kernel().cotutorial_validate_dag_v1, raw)
    waves: List[Dict[str, Any]] = []
    for row in out.decode("utf-8").splitlines():
        if not row.strip():
            continue
        wave_s, sid, actor, next_state = row.split("\t")
        waves.append({"wave": int(wave_s), "id": sid, "actor": actor, "next_state": next_state})
    return waves


def match_intent(query: str, catalog_entries: List[str]) -> Tuple[int, float]:
    q_bytes = query.encode("utf-8")
    c_bytes = ("\n".join(catalog_entries) + "\n").encode("utf-8")
    best_idx = ctypes.c_int32(-1)
    score_milli = ctypes.c_uint32(0)
    rc = _load_kernel().cotutorial_match_intent_v1(
        q_bytes, len(q_bytes), c_bytes, len(c_bytes), ctypes.byref(best_idx), ctypes.byref(score_milli),
    )
    if rc != 0:
        raise NativeArtifactError(f"cotutorial_match_intent_v1 failed with rc={rc}")
    return int(best_idx.value), float(score_milli.value) / 1000.0


_NEG_FOLD = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzacelnoszz")
_NEG_STRONG = frozenset({"anuluj", "zatrzymaj", "pomin", "zakaz", "cancel", "stop", "skip", "forbid"})
_NEG_PARTICLES = frozenset({"nie", "bez", "not", "no", "dont", "never", "without", "wont", "cant"})
_NEG_FILLER = frozenset({"prosze", "please", "wolno", "juz", "teraz", "sie", "ever", "just", "again", "yet"})
_NEG_ACTION_EXACT = frozenset({
    "run", "execute", "exec", "delete", "remove", "deploy", "push", "merge", "commit", "publish", "install",
    "restart", "start", "send", "apply", "change", "modify", "overwrite", "reveal", "share", "create", "issue",
    "drop", "reset", "wipe", "kill", "touch", "open", "click", "approve", "release", "upgrade", "update", "rm",
    "proceed", "continue", "use", "print", "show", "expose", "do", "rotate", "disable", "enable", "stop",
    "rob", "zrob",
})
_NEG_ACTION_STEMS = (
    "urucham", "uruchom", "odpal", "wykon", "usun", "usuw", "kasuj", "skasuj", "wdraz", "wdroz", "instal",
    "publik", "restart", "startuj", "wysyl", "wysl", "scal", "nadpis", "zmien", "modyfik", "edyt", "zatwierdz",
    "akceptuj", "otwier", "otworz", "klik", "wpisuj", "wpisz", "kopiuj", "przenos", "przenies", "wylacz",
    "wlacz", "aktualiz", "resetuj", "czysc", "wyczysc", "zapisuj", "zapisz", "udostepn", "ujawn", "pokazuj",
    "pokaz", "wydawaj", "wydaj", "tworz", "utworz", "generuj", "podmien", "commituj", "pushuj", "merguj",
)
# Read verbs count only right after an imperative prohibition (see negation_forbids_read in the kernel).
_NEG_READS = frozenset({
    "list", "read", "check", "display", "fetch", "inspect", "query", "listuj", "wylistuj", "czytaj", "odczytuj",
    "sprawdzaj", "wyswietlaj", "wypisuj", "pobieraj", "podawaj",
})


def _negation_forbids_read(toks: List[str], at: int) -> bool:
    before = toks[at - 1] if at > 0 else ""
    if toks[at] == "not":
        imperative, subject = before == "do", toks[at - 2] if at > 1 else ""
    else:
        imperative, subject = toks[at] in ("nie", "never", "dont"), before
    if not imperative or subject in ("i", "we", "you", "they"):
        return False
    return next((tok for tok in toks[at + 1:] if tok not in _NEG_FILLER), "") in _NEG_READS


def _detect_negation_fallback(query: str) -> bool:
    norm = (query or "").replace("n't", "nt").replace("n\u2019t", "nt")
    folded = "".join(ch if ch.isalnum() else " " for ch in norm.translate(_NEG_FOLD).lower())
    toks = [t for t in folded.split() if t]
    for i, tok in enumerate(toks):
        if tok in _NEG_STRONG:
            return True
        if tok not in _NEG_PARTICLES:
            continue
        if _negation_forbids_read(toks, i):
            return True
        seen = 0
        for nxt in toks[i + 1:]:
            if seen >= 2:
                break
            if nxt in _NEG_FILLER:
                continue
            seen += 1
            if nxt in _NEG_ACTION_EXACT or nxt.startswith(_NEG_ACTION_STEMS):
                return True
    return False


def detect_negation(query: str) -> bool:
    """Detect PL/EN negation or cancellation directives (`CONF-05`) via Rust kernel."""
    lib = _load_kernel()
    if hasattr(lib, "cotutorial_detect_negation_v1"):
        q_bytes = (query or "").encode("utf-8")
        out_flag = ctypes.c_int32(0)
        rc = lib.cotutorial_detect_negation_v1(q_bytes, len(q_bytes), ctypes.byref(out_flag))
        if rc != 0:
            raise NativeArtifactError(f"cotutorial_detect_negation_v1 failed with rc={rc}")
        return bool(out_flag.value)
    return _detect_negation_fallback(query)


def extract_slots(query: str) -> Dict[str, str]:
    """Deterministically extract non-secret operational slots (`origin`, `vm`, `browser`, `field`, `org`, `repo`, `entry`)."""
    lib = _load_kernel()
    if hasattr(lib, "cotutorial_extract_slots_v1"):
        raw = redact_secrets(query or "").encode("utf-8")
        out = _call_buf_fn(lib.cotutorial_extract_slots_v1, raw)
        slots: Dict[str, str] = {}
        for line in out.decode("utf-8").splitlines():
            if "\t" in line:
                k, v = line.split("\t", 1)
                slots[k] = v
        return slots
    return {}


def __getattr__(name: str) -> Any:
    if name in ("Tutorial", "TutorialRun", "TutorialStep", "TwinerdTarget", "KvmDemoAction"):
        from cotutorial import models
        return getattr(models, name)
    if name in ("plan_tutorial", "run_tutorial", "verify_tutorial"):
        from cotutorial import runner
        return getattr(runner, name)
    raise AttributeError(f"module 'cotutorial' has no attribute {name!r}")


__all__ = [
    "__version__",
    "NativeArtifactError",
    "Tutorial",
    "TutorialRun",
    "TutorialStep",
    "TwinerdTarget",
    "KvmDemoAction",
    "abi_version",
    "detect_negation",
    "extract_slots",
    "match_intent",
    "plan_tutorial",
    "redact_secrets",
    "run_tutorial",
    "sha256_canonical",
    "validate_dag",
    "verify_native_artifacts",
    "verify_tutorial",
]
