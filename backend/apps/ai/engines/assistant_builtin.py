"""Offline fallbacks for AI Assistant operations when no local LLM is configured.

These are deterministic text transformations built on the grammar/spelling
engines, curated phrase tables and an extractive summariser. Operations that
genuinely need a generative model (expand, explain, free translation) raise
``RequiresLLM`` so the UI can tell the user exactly what to configure.
"""
from __future__ import annotations

import math
import re
from collections import Counter

from .grammar import INFORMAL, REDUNDANT, WORDY, check_grammar
from .issues import remove_overlaps
from .ngram import CombinedModel
from .spelling import check_spelling
from .text_utils import match_case, split_sentences, tokenize


class RequiresLLM(Exception):
    pass


STOPWORDS = set("""a about above after again against all am an and any are as at be because been before being below
between both but by can could did do does doing down during each few for from further had has have having he her here
hers herself him himself his how i if in into is it its itself just me more most my myself no nor not now of off on once
only or other our ours ourselves out over own same she should so some such than that the their theirs them themselves
then there these they this those through to too under until up very was we were what when where which while who whom
why will with would you your yours yourself yourselves also may shall""".split())

SIMPLER_WORDS = {
    "utilize": "use", "utilise": "use", "utilization": "use", "commence": "begin", "commenced": "began",
    "approximately": "about", "facilitate": "help", "endeavor": "try", "endeavour": "try", "terminate": "end",
    "subsequently": "later", "numerous": "many", "sufficient": "enough", "additional": "more", "assist": "help",
    "assistance": "help", "demonstrate": "show", "indicate": "show", "obtain": "get", "purchase": "buy",
    "require": "need", "requires": "needs", "required": "needed", "inform": "tell", "initiate": "start",
    "objective": "goal", "optimal": "best", "prioritize": "rank", "regarding": "about", "concerning": "about",
    "ascertain": "find out", "comprehend": "understand", "consequently": "so", "nevertheless": "still",
    "notwithstanding": "despite", "aforementioned": "this", "henceforth": "from now on", "therein": "there",
    "whereby": "by which", "expedite": "speed up", "remuneration": "pay", "accomplish": "do", "modification": "change",
    "modify": "change", "implement": "carry out", "methodology": "method", "functionality": "feature",
    "in excess of": "more than", "a sufficient number of": "enough", "at an early date": "soon",
}
PROFESSIONAL_WORDS = {
    "buy": "purchase", "kids": "children", "boss": "manager", "a lot of": "a significant amount of",
    "lots of": "numerous", "find out": "determine", "think about": "consider", "look into": "investigate",
    "make sure": "ensure", "go up": "increase", "goes up": "increases", "go down": "decrease", "put off": "postpone",
    "talk about": "discuss", "really": "", "very good": "excellent", "very bad": "poor", "thanks": "thank you",
    "huge": "substantial", "fix the": "resolve the", "get back to you": "respond to you",
}
CONTRACTIONS = {
    "don't": "do not", "doesn't": "does not", "didn't": "did not", "can't": "cannot", "couldn't": "could not",
    "won't": "will not", "wouldn't": "would not", "shouldn't": "should not", "isn't": "is not", "aren't": "are not",
    "wasn't": "was not", "weren't": "were not", "haven't": "have not", "hasn't": "has not", "hadn't": "had not",
    "it's": "it is", "that's": "that is", "there's": "there is", "i'm": "I am", "you're": "you are",
    "we're": "we are", "they're": "they are", "i've": "I have", "we've": "we have", "they've": "they have",
    "i'll": "I will", "we'll": "we will", "you'll": "you will", "they'll": "they will", "let's": "let us",
    "i'd": "I would", "we'd": "we would", "mustn't": "must not", "needn't": "need not",
}
REVERSE_CONTRACTIONS = {v.lower(): k for k, v in CONTRACTIONS.items() if k not in {"let's"}}
SYNONYMS = {
    "important": "crucial", "improve": "enhance", "quick": "rapid", "many": "numerous", "often": "frequently",
    "think": "believe", "problem": "issue", "goal": "objective", "main": "primary", "whole": "entire",
    "enough": "sufficient", "chance": "opportunity", "easy": "simple", "hard": "difficult", "big": "large",
}


def _replace_phrases(text: str, table: dict[str, str]) -> str:
    for phrase in sorted(table, key=len, reverse=True):
        replacement = table[phrase]
        pattern = re.compile(r"(?<![\w'])" + re.escape(phrase) + r"(?![\w'])", re.IGNORECASE)
        text = pattern.sub(lambda m: match_case(m.group(0), replacement) if replacement else "", text)
    text = re.sub(r" {2,}", " ", text)
    text = re.sub(r" ([,.;:!?])", r"\1", text)
    return text


def _capitalize_sentences(text: str) -> str:
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), text)


def apply_corrections(text: str, model: CombinedModel, personal_words: set[str] | None = None) -> str:
    """Apply the top suggestion of every grammar and spelling issue (spelling first)."""
    for _ in range(3):
        issues = check_spelling(text, model, personal_words) + check_grammar(text, {"block_complete": True},
                                                                             enabled_categories={"grammar"})
        issues = [i for i in remove_overlaps(issues) if i.replacements]
        if not issues:
            break
        for issue in sorted(issues, key=lambda i: -i.start):
            text = text[:issue.start] + issue.replacements[0] + text[issue.end:]
    return text


def improve(text: str, model: CombinedModel) -> str:
    text = apply_corrections(text, model)
    text = _replace_phrases(text, REDUNDANT)
    text = _replace_phrases(text, {k: v for k, v in WORDY.items() if v})
    text = re.sub(r"\b(very|really|extremely) (very|really|extremely)\b", r"\1", text, flags=re.IGNORECASE)
    return _capitalize_sentences(text.strip())


def professional(text: str, model: CombinedModel) -> str:
    text = improve(text, model)
    text = _replace_phrases(text, INFORMAL)
    text = _replace_phrases(text, CONTRACTIONS)
    text = _replace_phrases(text, PROFESSIONAL_WORDS)
    text = re.sub(r"!+", ".", text)
    return _capitalize_sentences(text.strip())


def informal(text: str, model: CombinedModel) -> str:
    text = apply_corrections(text, model)
    text = _replace_phrases(text, REVERSE_CONTRACTIONS)
    text = _replace_phrases(text, {v: k for k, v in PROFESSIONAL_WORDS.items() if v and len(v.split()) <= 3})
    return _capitalize_sentences(text.strip())


def simplify(text: str, model: CombinedModel) -> str:
    text = improve(text, model)
    text = _replace_phrases(text, SIMPLER_WORDS)
    sentences = []
    for span in split_sentences(text):
        s = span.text
        words = s.split()
        if len(words) > 25:
            # Split long sentences at a coordinating conjunction or semicolon near the middle.
            parts = re.split(r";\s+|,\s+(?:and|but|so|which|while)\s+", s, maxsplit=1)
            if len(parts) == 2 and len(parts[0].split()) > 6 and len(parts[1].split()) > 4:
                first = parts[0].rstrip(",;") + "."
                second = parts[1][0].upper() + parts[1][1:]
                if second.lower().startswith("which "):
                    second = "This " + second[6:]
                s = f"{first} {second}"
        sentences.append(s)
    return _capitalize_sentences(" ".join(sentences))


def rewrite(text: str, model: CombinedModel) -> str:
    text = improve(text, model)
    return _replace_phrases(text, SYNONYMS)


def summarize(text: str, ratio: float = 0.3, max_sentences: int = 7) -> str:
    """Extractive summary using TextRank over sentence similarity."""
    sentences = []
    for line in re.split(r"\n+", text):
        line = line.strip()
        # Skip headings and labels: short lines without sentence punctuation.
        if not line or (len(line.split()) < 8 and not line.endswith((".", "!", "?"))):
            continue
        sentences.extend(s.text.strip() for s in split_sentences(line) if len(s.text.split()) >= 4)
    if len(sentences) <= 2:
        return " ".join(sentences) if sentences else text.strip()
    bags = []
    for s in sentences:
        toks = [t.lower() for t in tokenize(s) if t.isalpha() and t.lower() not in STOPWORDS]
        bags.append(Counter(toks))
    n = len(sentences)
    sim = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i == j or not bags[i] or not bags[j]:
                continue
            overlap = sum((bags[i] & bags[j]).values())
            if overlap:
                sim[i][j] = overlap / (math.log(len(bags[i]) + 1) + math.log(len(bags[j]) + 1))
    scores = [1.0] * n
    for _ in range(30):
        new = []
        for i in range(n):
            total = 0.0
            for j in range(n):
                if sim[j][i]:
                    out = sum(sim[j]) or 1
                    total += sim[j][i] / out * scores[j]
            new.append(0.15 + 0.85 * total)
        scores = new
    # Favour the opening sentence slightly: documents often state their topic first.
    scores[0] *= 1.15
    count = max(1, min(max_sentences, round(n * ratio)))
    chosen = sorted(sorted(range(n), key=lambda i: -scores[i])[:count])
    return " ".join(sentences[i] for i in chosen)


def continue_writing(text: str, model: CombinedModel, sentences: int = 2) -> str:
    tokens = [t.lower() for t in tokenize(text)]
    out: list[str] = []
    context = tuple(["<s>"] + tokens[-3:]) if not tokens or tokens[-1] in {".", "!", "?"} else tuple(tokens[-3:])
    for _ in range(sentences):
        continuation, confidence = model.continue_sentence(context, max_tokens=20, min_context=1, min_prob=0.0)
        if not continuation:
            break
        out.append(continuation)
        context = ("<s>",) if continuation.endswith((".", "!", "?")) else tuple(tokenize(continuation.lower())[-3:])
    if not out:
        raise RequiresLLM("The offline statistical model has no confident continuation for this text. "
                          "Configure a local LLM (e.g. Ollama) in Settings for free-form writing.")
    joined = " ".join(out)
    needs_space = text and not text.endswith((" ", "\n"))
    return (" " if needs_space else "") + joined


def run_builtin(operation: str, text: str, model: CombinedModel, options: dict) -> str:
    tone = (options.get("tone") or "").lower()
    if operation == "correct_grammar":
        return apply_corrections(text, model)
    if operation == "improve":
        return improve(text, model)
    if operation == "rewrite":
        return rewrite(text, model)
    if operation == "professional":
        return professional(text, model)
    if operation == "simplify":
        return simplify(text, model)
    if operation == "summarize":
        return summarize(text)
    if operation == "continue":
        return continue_writing(text, model)
    if operation == "change_tone":
        if tone in {"formal", "professional", "technical"}:
            return professional(text, model)
        if tone in {"informal", "conversational", "friendly", "casual"}:
            return informal(text, model)
        return improve(text, model)
    if operation in {"expand", "explain", "translate"}:
        labels = {"expand": "Expanding text", "explain": "Explaining text", "translate": "Translation"}
        raise RequiresLLM(f"{labels[operation]} needs a local language model. An administrator can configure Ollama or "
                          "another offline LLM server in Settings → AI Provider"
                          + (" (or a self-hosted LibreTranslate server for translation)." if operation == "translate" else "."))
    raise ValueError(f"Unknown operation: {operation}")
