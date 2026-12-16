"""Tokenisation and sentence utilities shared by the offline AI engines."""
from __future__ import annotations

import re
from dataclasses import dataclass

TOKEN_RE = re.compile(r"[A-Za-z0-9À-ɏ]+(?:['’\-][A-Za-z0-9À-ɏ]+)*|[.,;:!?]")
WORD_RE = re.compile(r"[A-Za-zÀ-ɏ]+(?:['’][A-Za-z]+)*")
SENTENCE_END = {".", "!", "?"}
ABBREVIATIONS = {"mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "e.g", "i.e", "inc", "ltd", "co", "no",
                 "fig", "approx", "dept", "est", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct",
                 "nov", "dec", "mon", "tue", "wed", "thu", "fri", "sat", "sun"}


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text.replace("’", "'"))


def tokenize_lower(text: str) -> list[str]:
    return [t.lower() for t in tokenize(text)]


@dataclass
class Span:
    start: int
    end: int
    text: str


def split_sentences(text: str) -> list[Span]:
    """Split text into sentences, keeping character offsets."""
    spans: list[Span] = []
    start = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in ".!?":
            # Skip abbreviations and decimals
            j = i
            while j + 1 < n and text[j + 1] in ".!?\"')”’":
                j += 1
            word_match = re.search(r"([A-Za-z.]+)$", text[start:i])
            prev_word = word_match.group(1).lower().rstrip(".") if word_match else ""
            next_char = text[j + 1] if j + 1 < n else ""
            is_decimal = ch == "." and i > 0 and text[i - 1].isdigit() and next_char.isdigit()
            if not is_decimal and prev_word not in ABBREVIATIONS and (next_char == "" or next_char.isspace()):
                spans.append(Span(start, j + 1, text[start:j + 1]))
                i = j + 1
                while i < n and text[i].isspace():
                    i += 1
                start = i
                continue
        elif ch == "\n":
            if text[start:i].strip():
                spans.append(Span(start, i, text[start:i]))
            start = i + 1
        i += 1
    if text[start:].strip():
        spans.append(Span(start, n, text[start:n]))
    # Trim leading whitespace inside spans
    result = []
    for s in spans:
        lead = len(s.text) - len(s.text.lstrip())
        trail = len(s.text) - len(s.text.rstrip())
        if s.text.strip():
            result.append(Span(s.start + lead, s.end - trail, s.text.strip()))
    return result


def detokenize(tokens: list[str]) -> str:
    out = ""
    for tok in tokens:
        if tok in {".", ",", ";", ":", "!", "?"} or not out:
            out += tok
        else:
            out += " " + tok
    return out


def match_case(source: str, target: str) -> str:
    """Apply the capitalisation pattern of source to target."""
    if not source or not target:
        return target
    if source.isupper() and len(source) > 1:
        return target.upper()
    if source[0].isupper():
        return target[0].upper() + target[1:]
    return target


def sentence_at(text: str, offset: int) -> Span | None:
    for span in split_sentences(text):
        if span.start <= offset <= span.end:
            return span
    return None
