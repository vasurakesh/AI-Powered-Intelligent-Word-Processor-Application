"""Contextual spelling correction (offline).

Candidates come from an edit-distance search over a bundled English frequency
dictionary (pyspellchecker), the user's personal dictionary and vocabulary
learned from their documents. Candidates are ranked with the n-gram language
model using the words *around* the misspelling, so "I am going to the ofice"
prefers "office" because "the office" is likely in context.

Real-word errors (correctly spelled but wrong in context, e.g. "there" vs
"their") are detected with confusion sets scored by the same model.
"""
from __future__ import annotations

import math
import re
import threading
from dataclasses import dataclass
from functools import lru_cache

from .issues import Issue
from .ngram import BOS, CombinedModel
from .text_utils import match_case

_WORD_WITH_POS = re.compile(r"[A-Za-zÀ-ɏ]+(?:['’][A-Za-z]+)*")
_lock = threading.Lock()
_checker = None

CONFUSION_SETS = [
    {"their", "there"}, {"your", "you're"}, {"its", "it's"}, {"then", "than"}, {"affect", "effect"},
    {"accept", "except"}, {"lose", "loose"}, {"weather", "whether"}, {"principal", "principle"},
    {"advice", "advise"}, {"complement", "compliment"}, {"stationary", "stationery"}, {"quiet", "quite"},
    {"piece", "peace"}, {"brake", "break"}, {"desert", "dessert"}, {"passed", "past"}, {"whose", "who's"},
    {"site", "sight"}, {"council", "counsel"}, {"later", "latter"}, {"lead", "led"}, {"farther", "further"},
    {"personal", "personnel"}, {"ensure", "insure"}, {"breath", "breathe"}, {"cloths", "clothes"},
    {"dairy", "diary"}, {"formally", "formerly"}, {"to", "too"},
]
CONFUSION_INDEX = {w: s for s in CONFUSION_SETS for w in s}

# Words the frequency dictionary lacks but professional writing uses often.
EXTRA_VOCABULARY = {
    "ai", "api", "apis", "app", "apps", "backend", "frontend", "dashboard", "dashboards", "login", "logout", "online",
    "offline", "email", "emails", "website", "websites", "workflow", "workflows", "docx", "pdf", "covid", "upskill",
    "stakeholder", "stakeholders", "onboarding", "chatbot", "chatbots", "blockchain", "cybersecurity", "devops",
    "kubernetes", "docker", "postgresql", "django", "react", "typescript", "javascript", "nginx", "redis", "celery",
    "llm", "llms", "nlp", "ocr", "kpi", "kpis", "roi", "hr", "it", "ceo", "cto", "cfo", "coo", "mou", "sop", "sops",
    "faq", "faqs", "url", "urls", "ui", "ux", "wifi", "smartphone", "smartphones", "username", "usernames", "ok",
    "inbox", "timeline", "timelines", "startup", "startups", "fintech", "ecommerce", "webinar", "webinars", "bengaluru",
    "mumbai", "delhi", "chennai", "hyderabad", "kolkata", "pune", "india", "indian", "rupees", "lakh", "lakhs", "crore",
    "crores", "gst", "pan", "aadhaar",
}


def get_checker():
    global _checker
    if _checker is None:
        with _lock:
            if _checker is None:
                from spellchecker import SpellChecker

                checker = SpellChecker(language="en", distance=2)
                checker.word_frequency.load_words(EXTRA_VOCABULARY)
                _checker = checker
    return _checker


_LETTERS = "abcdefghijklmnopqrstuvwxyz'-"


def _edits1(word: str) -> set[str]:
    splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    deletes = [a + b[1:] for a, b in splits if b]
    transposes = [a + b[1] + b[0] + b[2:] for a, b in splits if len(b) > 1]
    replaces = [a + c + b[1:] for a, b in splits if b for c in _LETTERS]
    inserts = [a + c + b for a, b in splits for c in _LETTERS]
    return set(deletes + transposes + replaces + inserts)


_vocab: frozenset[str] | None = None


def vocabulary() -> frozenset[str]:
    global _vocab
    if _vocab is None:
        _vocab = frozenset(get_checker().word_frequency.dictionary.keys())
    return _vocab


@lru_cache(maxsize=20000)
def dictionary_candidates(word: str) -> tuple[str, ...]:
    """Known words within edit distance 1 (or 2 if none at distance 1). Fast set lookups only."""
    vocab = vocabulary()
    e1 = _edits1(word)
    found = {w for w in e1 if w in vocab}
    if not found and len(word) <= 20:
        found = {w2 for w1 in e1 for w2 in _edits1(w1) if w2 in vocab}
    return tuple(sorted(found))


# British / Indian / Commonwealth spellings are accepted when the American form is in the dictionary.
_BRITISH_SUFFIXES = (
    ("isations", "izations"), ("isation", "ization"), ("ising", "izing"), ("ised", "ized"), ("ises", "izes"),
    ("ise", "ize"), ("ysing", "yzing"), ("ysed", "yzed"), ("yse", "yze"), ("ours", "ors"), ("our", "or"),
    ("ourable", "orable"), ("ourite", "orite"), ("tres", "ters"), ("tre", "ter"), ("logue", "log"),
    ("lled", "led"), ("lling", "ling"), ("ller", "ler"), ("ence", "ense"), ("gramme", "gram"),
    ("ement", "ment"),
)


@lru_cache(maxsize=50000)
def _british_variant_known(word: str) -> bool:
    vocab = vocabulary()
    for gb, us in _BRITISH_SUFFIXES:
        if word.endswith(gb) and len(word) - len(gb) >= 2 and word[: -len(gb)] + us in vocab:
            return True
    return False


@lru_cache(maxsize=50000)
def is_known(word: str) -> bool:
    return word in vocabulary() or _british_variant_known(word)


@dataclass
class WordToken:
    text: str
    start: int
    end: int


def word_tokens(text: str) -> list[WordToken]:
    return [WordToken(m.group(0), m.start(), m.end()) for m in _WORD_WITH_POS.finditer(text)]


def _context(tokens: list[WordToken], index: int, size: int = 3) -> tuple[str, ...]:
    ctx = [t.text.lower() for t in tokens[max(0, index - size):index]]
    if index < size:
        ctx = [BOS] + ctx
    return tuple(ctx)


def _is_candidate_word(word: str) -> bool:
    if len(word) < 2 or len(word) > 40:
        return False
    if any(ch.isdigit() for ch in word):
        return False
    if word.isupper() and len(word) <= 6:  # acronyms
        return False
    if re.search(r"[a-z][A-Z]", word):  # camelCase / product names
        return False
    return True


def _context_score(model: CombinedModel, candidate: str, tokens, index) -> float:
    prev_ctx = _context(tokens, index)
    score = model.log_score(candidate, prev_ctx)
    if index + 1 < len(tokens):
        nxt = tokens[index + 1].text.lower()
        score += 0.6 * model.log_score(nxt, prev_ctx[-2:] + (candidate,))
    return score


def rank_candidates(word: str, tokens, index, model: CombinedModel, personal_words: set[str], limit: int = 5) -> list[str]:
    checker = get_checker()
    lower = word.lower()
    cands = set(dictionary_candidates(lower))
    cands |= {w for w in personal_words if _edit_distance_le(lower, w.lower(), 2)}
    cands.discard(lower)
    if not cands:
        return []
    scored = []
    for cand in cands:
        freq = checker.word_usage_frequency(cand) or 1e-9
        distance = _distance(lower, cand)
        ctx = _context_score(model, cand, tokens, index)
        # Context dominates; frequency and edit distance break ties.
        score = ctx + 0.35 * math.log(freq) - 1.5 * distance
        scored.append((score, cand))
    scored.sort(reverse=True)
    return [match_case(word, c) for _, c in scored[:limit]]


def _edit_distance_le(a: str, b: str, limit: int) -> bool:
    if abs(len(a) - len(b)) > limit:
        return False
    return _distance(a, b) <= limit


def _distance(a: str, b: str) -> int:
    """Damerau-Levenshtein (optimal string alignment) distance."""
    if a == b:
        return 0
    prev2 = None
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        prev2, prev = prev, cur
    return prev[-1]


def check_spelling(text: str, model: CombinedModel, personal_words: set[str] | None = None,
                   document_vocabulary: set[str] | None = None, check_real_words: bool = True) -> list[Issue]:
    personal = {w.lower() for w in (personal_words or set())}
    vocab = {w.lower() for w in (document_vocabulary or set())}
    tokens = word_tokens(text)
    issues: list[Issue] = []
    lowered = [t.text.lower().replace("’", "'") for t in tokens]
    unknown = {w for w, t in zip(lowered, tokens) if _is_candidate_word(t.text) and not is_known(w)}
    for i, tok in enumerate(tokens):
        word = tok.text
        lw = lowered[i]
        if not _is_candidate_word(word):
            continue
        if lw in personal or lw in vocab:
            continue
        if lw in unknown:
            # Capitalised words in mid-sentence are probably names; only flag if a close match exists.
            is_name = word[0].isupper() and i > 0 and text[max(0, tok.start - 2):tok.start].strip() not in {".", "!", "?"}
            if "'" in lw:
                base = lw.split("'")[0]
                if is_known(base):
                    continue
            suggestions = rank_candidates(word, tokens, i, model, personal)
            if is_name and (not suggestions or _distance(lw, suggestions[0].lower()) > 1):
                continue
            issues.append(Issue(
                start=tok.start, end=tok.end, type="spelling", rule="SPELLING",
                message=f"Possible spelling mistake: “{word}”",
                explanation=("This word is not in the dictionary. The suggestions are ranked using the "
                             "surrounding words, so the most likely word in this context comes first."),
                replacements=suggestions,
            ))
        elif check_real_words and lw in CONFUSION_INDEX:
            alternatives = CONFUSION_INDEX[lw] - {lw}
            current = _context_score(model, lw, tokens, i)
            best = None
            for alt in alternatives:
                score = _context_score(model, alt, tokens, i)
                if score > current + 2.5 and (best is None or score > best[0]):
                    best = (score, alt)
            if best:
                issues.append(Issue(
                    start=tok.start, end=tok.end, type="spelling", rule="CONTEXT_WORD",
                    message=f"“{word}” may be the wrong word here",
                    explanation=(f"“{word}” is spelled correctly but “{best[1]}” fits the "
                                 "surrounding words much better. These words are commonly confused."),
                    replacements=[match_case(word, best[1])],
                ))
    return issues
