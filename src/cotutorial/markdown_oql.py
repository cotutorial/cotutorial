"""Select a single, explicit OQL source from a UTF-8 Markdown document."""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass

from cotutorial.oql_bridge import OQL_GRAMMAR_VERSION

# Track other languages and longer example fences too. Only a column-one
# opener with the entire info string "oql" can contribute scenario text.
_FENCE = re.compile(r"( {0,3}(?:(?:[-+*]|[0-9]{1,9}[.)])[ \t]+)?)(`{3,}|~{3,})(.*)")
_RAW_HTML = re.compile(r" {0,3}<(pre|code|script|style|textarea|blockquote|details|div)(?:\s|>|$)", re.IGNORECASE)


@dataclass(frozen=True)
class MarkdownOqlBlock:
    block_id: int
    start_line: int
    end_line: int
    source: str
    markdown_sha256: str

    def provenance(self) -> dict[str, object]:
        return {
            "schema": "cotutorial.markdown-oql/v1",
            "markdown_sha256": self.markdown_sha256,
            "block_sha256": hashlib.sha256(self.source.encode("utf-8")).hexdigest(),
            "block_id": self.block_id,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "oql_version": OQL_GRAMMAR_VERSION,
            "execution_allowed": False,
        }


def _html_terminator(line: str) -> str:
    if re.match(r" {0,3}<!--", line):
        return "-->"
    tag = _RAW_HTML.match(line)
    return f"</{tag[1].lower()}>" if tag else ""


def extract_oql_blocks(markdown: str) -> list[MarkdownOqlBlock]:
    """Return exact fence bodies in order, with inclusive, one-based body lines."""
    digest = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
    blocks = []
    fence = ""
    opened = 0
    body: list[str] | None = None
    html_end = ""
    # newline="" preserves CR, LF and CRLF, including the last body newline.
    lines = io.StringIO(markdown.removeprefix("\ufeff"), newline="")
    for number, line in enumerate(lines, 1):
        content = line.rstrip("\r\n")
        if not fence:
            html_end = html_end or _html_terminator(content)
            if html_end:
                if html_end in content.lower():
                    html_end = ""
                continue

        match = _FENCE.fullmatch(content)
        if fence:
            if match and not match[1].strip() and match[2].startswith(fence) and not match[3].strip(" \t"):
                if body is not None:
                    blocks.append(MarkdownOqlBlock(
                        len(blocks) + 1, opened + 1, number - 1, "".join(body), digest,
                    ))
                fence = ""
                body = None
            elif body is not None:
                body.append(line)
            continue

        if match:
            indent, marker, info = match.groups()
            if marker[0] == "`" and "`" in info:
                continue  # Backticks are forbidden inside a backtick fence's info string.
            fence, opened = marker, number
            body = [] if not indent and info.strip(" \t") == "oql" else None

    if fence:
        raise ValueError(f"Unclosed Markdown code fence at line {opened}")
    return blocks


def select_oql_block(markdown: str, block_id: int | None = None) -> MarkdownOqlBlock:
    """Check the entire document before accepting even an explicitly chosen block."""
    blocks = extract_oql_blocks(markdown)
    if not blocks:
        raise ValueError("No top-level fenced oql block found in Markdown")
    if block_id is None:
        if len(blocks) != 1:
            raise ValueError(f"Found {len(blocks)} OQL blocks. Choose one with --block 1..{len(blocks)}")
        return blocks[0]
    if not 1 <= block_id <= len(blocks):
        raise ValueError(f"--block must be in 1..{len(blocks)}")
    return blocks[block_id - 1]
