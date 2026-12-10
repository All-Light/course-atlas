"""Text utilities: HTML to Markdown, normalisation, and grounding checks."""

from __future__ import annotations

import html
import re
import unicodedata
from html.parser import HTMLParser

LANG_CODES = {"swe": "sv", "sv": "sv", "eng": "en", "en": "en"}

_BLOCK = {"p", "div", "section", "article", "header", "footer", "table", "tr", "blockquote"}
_SKIP = {"script", "style", "noscript", "nav", "svg", "form", "button", "template"}


class _MarkdownBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.lists: list[list[int]] = []  # stack of [ordered(0/1), counter]
        self.skip = 0
        self.has_content = False

    def _newline(self, n: int = 1) -> None:
        if not self.has_content:
            return
        tail = "".join(self.out[-6:]).rstrip(" ")
        have = len(tail) - len(tail.rstrip("\n"))
        if have < n:
            self.out.append("\n" * (n - have))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP:
            self.skip += 1
            return
        if self.skip:
            return
        if tag in _BLOCK:
            self._newline(2)
        elif re.fullmatch(r"h[1-6]", tag):
            self._newline(2)
            self.out.append("#" * int(tag[1]) + " ")
        elif tag == "br":
            self.out.append("\n")
        elif tag in ("ul", "ol"):
            self._newline(1 if self.lists else 2)
            self.lists.append([1 if tag == "ol" else 0, 0])
        elif tag == "li":
            self._newline(1)
            indent = "  " * max(len(self.lists) - 1, 0)
            if self.lists and self.lists[-1][0]:
                self.lists[-1][1] += 1
                self.out.append(f"{indent}{self.lists[-1][1]}. ")
            else:
                self.out.append(f"{indent}- ")
        elif tag in ("strong", "b"):
            self.out.append("**")
        elif tag in ("em", "i"):
            self.out.append("*")
        elif tag in ("td", "th"):
            self.out.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self.skip = max(self.skip - 1, 0)
            return
        if self.skip:
            return
        if tag in _BLOCK or re.fullmatch(r"h[1-6]", tag):
            self._newline(2)
        elif tag in ("ul", "ol"):
            if self.lists:
                self.lists.pop()
            self._newline(2 if not self.lists else 1)
        elif tag in ("strong", "b"):
            self.out.append("**")
        elif tag in ("em", "i"):
            self.out.append("*")

    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        if data.strip():
            self.has_content = True
        self.out.append(re.sub(r"\s+", " ", data))


def html_to_markdown(fragment: str | None) -> str:
    """Convert an HTML fragment to compact Markdown (headings, lists, emphasis, paragraphs)."""
    if not fragment:
        return ""
    if "<" not in fragment:
        return clean_text(html.unescape(fragment))
    builder = _MarkdownBuilder()
    builder.feed(fragment)
    builder.close()
    text = clean_text("".join(builder.out))
    text = re.sub(r"\*\*\s*\*\*", "", text)  # empty emphasis left by markup
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(line if line.strip() else "" for line in lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"(?m)^ (?=\S)", "", text)
    return text.strip()


def clean_text(text: str) -> str:
    """Unicode clean-up that never changes meaning: soft hyphens, NBSP, zero-width chars."""
    text = unicodedata.normalize("NFC", text)
    text = text.replace("­", "").replace("​", "").replace("﻿", "")
    text = text.replace(" ", " ").replace(" ", " ")
    return re.sub(r"[ \t]+", " ", text)


_PUNCT_EDGES = " \t\n-–—•*·;:,.()"


def normalize_for_match(text: str) -> str:
    """Aggressive normalisation used only for comparing spans (grounding), never stored."""
    text = clean_text(html.unescape(text)).casefold()
    text = re.sub(r"[*_`#]", "", text)  # markdown emphasis
    text = text.replace("–", "-").replace("—", "-").replace("’", "'").replace("”", '"')
    text = text.replace("“", '"')
    text = re.sub(r"\s+", " ", text)
    return text.strip(_PUNCT_EDGES)


def is_grounded(span: str, source: str) -> bool:
    """True if `span` occurs in `source` up to whitespace, case, emphasis and edge punctuation."""
    needle = normalize_for_match(span)
    return bool(needle) and needle in normalize_for_match(source)


def lang_strings(value: dict | None) -> dict[str, str]:
    """Susa-navet LangString -> {"sv": ..., "en": ...} (Markdown-cleaned)."""
    out: dict[str, str] = {}
    if not isinstance(value, dict):
        return out
    for item in value.get("strings", []):
        lang = LANG_CODES.get(item.get("lang", ""), item.get("lang", ""))
        text = item.get("value")
        if lang and text and text.strip() and lang not in out:
            out[lang] = html_to_markdown(text) if "<" in text else clean_text(text).strip()
    return out
