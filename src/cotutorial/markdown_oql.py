"""Select a single, explicit OQL source from a UTF-8 Markdown document."""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass
from html.parser import HTMLParser

from cotutorial.oql_bridge import OQL_GRAMMAR_VERSION

# Track other languages and longer example fences too. Only a column-one
# opener with the entire info string "oql" can contribute scenario text.
_FENCE = re.compile(r"( {0,3}(?:(?:[-+*]|[0-9]{1,9}[.)])[ \t]+)?)(`{3,}|~{3,})(.*)")
_HTML_OPEN = re.compile(r" {0,3}<(?:[a-zA-Z][a-zA-Z0-9._:-]*(?=[ \t>]|/>|$)|!--|!\[CDATA\[|![A-Z]|\?)")
_INLINE_RAW = re.compile(
    r"(?<!\\)<(?:!--|!\[CDATA\[|\?|(?:pre|details|code|script|style|textarea)(?=[ \t>]|$))",
    re.IGNORECASE,
)
_CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)")
_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}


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


class _HtmlExample(HTMLParser):
    """Track the outer element without treating text in comments as closing tags."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.tag = ""
        self.depth = 0
        self.terminator = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _VOID_TAGS:
            return
        if not self.depth:
            self.tag = tag
        if tag == self.tag:
            self.depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == self.tag and self.depth:
            self.depth -= 1

    @property
    def active(self) -> bool:
        # HTMLParser buffers an incomplete tag or comment across lines.
        return bool(self.terminator or self.depth or self.rawdata)

    def consume_line(self, line: str) -> bool:
        if not self.active:
            if "<" not in line or line.startswith(("    ", "\t")) or line.lstrip(" ").startswith(">"):
                return False
            # A comment can start after ordinary prose. A literal marker in
            # an inline code span must not hide a later top-level block.
            line = _CODE_SPAN.sub(" ", line)
            start = _HTML_OPEN.match(line) or _INLINE_RAW.search(line)
            if not start:
                return False
            line = line[start.start():]
            # Keep long raw examples out of the parser's incremental buffer.
            for start, end in (("<!--", "-->"), ("<![CDATA[", "]]>"), ("<?", "?>")):
                if line.lstrip(" ").startswith(start):
                    self.terminator = end
                    break
        if self.terminator:
            _, closed, line = line.partition(self.terminator)
            if not closed:
                return True
            self.terminator = ""
        self.feed(line + "\n")
        return True


def _document_lines(markdown: str) -> enumerate[str]:
    # Keep CR, LF and CRLF, including the last newline of each body.
    lines = io.StringIO(markdown.removeprefix("\ufeff"), newline="")
    delimiter = lines.readline().rstrip("\r\n")
    if delimiter in {"---", "+++"}:
        # Never deserialize metadata. Require a field or JSON object before
        # treating an initial horizontal rule as a front matter delimiter.
        endings = {"---", "..."} if delimiter == "---" else {"+++"}
        in_metadata = False
        for number, line in enumerate(lines, 2):
            if in_metadata:
                if line.rstrip("\r\n") in endings:
                    return enumerate(lines, number + 1)
                continue
            first = line.strip()
            if not first or first.startswith("#"):
                continue
            if first != "{" and not re.match(r"[\w.-]+\s*(?::(?:\s|$)|=)", first):
                break
            in_metadata = True
        if in_metadata:
            raise ValueError("Unclosed Markdown front matter at line 1")
    lines.seek(0)
    return enumerate(lines, 1)


def _closes_fence(line: str, marker: str, list_indent: int) -> bool:
    trimmed = line.lstrip(" \t")
    if not trimmed.startswith(marker) or trimmed.rstrip(" \t").strip(marker[0]):
        return False
    indent = line[:len(line) - len(trimmed)]
    return len(indent.expandtabs(4)) <= list_indent + 3


def extract_oql_blocks(markdown: str) -> list[MarkdownOqlBlock]:
    """Return exact fence bodies in order, with inclusive, one-based body lines."""
    digest = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
    blocks = []
    fence = ""
    list_indent = 0
    opened = 0
    body: list[str] | None = None
    html = _HtmlExample()
    for number, line in _document_lines(markdown):
        content = line.rstrip("\r\n")
        if fence:
            if _closes_fence(content, fence, list_indent):
                if body is not None:
                    blocks.append(MarkdownOqlBlock(
                        len(blocks) + 1, opened + 1, number - 1, "".join(body), digest,
                    ))
                fence = ""
                body = None
            elif body is not None:
                body.append(line)
            continue

        match = _FENCE.fullmatch(content)
        if (html.active or not match) and html.consume_line(content):
            continue
        if match:
            indent, marker, info = match.groups()
            if marker[0] == "`" and "`" in info:
                continue  # Backticks are forbidden inside a backtick fence's info string.
            fence, opened = marker, number
            list_indent = len(indent.expandtabs(4)) if indent.strip() else 0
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
