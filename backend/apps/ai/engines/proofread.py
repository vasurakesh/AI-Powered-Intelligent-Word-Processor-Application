"""Grammarly-style proofreading with a local language model.

The model is asked for the *corrected text* rather than a list of error spans: language models are far
better at rewriting a paragraph correctly than at reporting exact character offsets. The corrected text is
then compared with the original word by word, and every difference becomes one suggestion card
("Add an article", "Correct the spelling", "Change the verb form", ...), with the replacement and a short
explanation. Sentences the model rewrote for clarity are returned separately as "Improve your text" cards.
"""
from __future__ import annotations

import difflib
import json
import re

from .issues import Issue

TOKEN_RE = re.compile(r"[A-Za-z0-9\u00C0-\u024F]+(?:['’\-][A-Za-z0-9\u00C0-\u024F]+)*|[ \t]+|\n|\s|[^\w\s]|_")
WORD_RE = re.compile(r"[A-Za-z0-9\u00C0-\u024F]")
OBJECT_CHAR = "\ufffc"

ARTICLES = {"a", "an", "the"}
PREPOSITIONS = {"about", "above", "across", "after", "against", "along", "among", "around", "at", "before", "behind",
                "below", "beside", "between", "by", "during", "for", "from", "in", "inside", "into", "near", "of", "off",
                "on", "onto", "out", "over", "since", "through", "throughout", "till", "to", "toward", "towards", "under",
                "until", "up", "upon", "with", "within", "without"}
PUNCT_NAMES = {",": "comma", ".": "period", ";": "semicolon", ":": "colon", "!": "exclamation mark",
               "?": "question mark", "'": "apostrophe", "’": "apostrophe", "-": "hyphen", '"': "quotation mark"}

EXPLANATIONS = {
    "Add an article": "A singular countable noun usually needs an article (a, an or the) in front of it.",
    "Remove the article": "This noun does not need an article here.",
    "Correct the article": "Use the article that fits the noun: \"an\" before a vowel sound, \"a\" before a consonant "
                           "sound, \"the\" for something specific.",
    "Correct the spelling": "This word appears to be misspelled.",
    "Fix capitalization": "Capitalize the first word of a sentence and proper nouns; use lower case elsewhere.",
    "Change the verb form": "The verb should agree with its subject and fit the tense of the sentence.",
    "Change the word form": "A different form of this word fits the sentence grammatically.",
    "Change the preposition": "This preposition does not fit the phrase; another one is idiomatic here.",
    "Add the missing word": "A word seems to be missing, which makes the sentence ungrammatical or unclear.",
    "Remove the unnecessary word": "This word is redundant or makes the sentence ungrammatical.",
    "Correct the word choice": "This word does not fit the context; the suggested word is the one usually meant here.",
    "Rephrase for correctness": "This part of the sentence is ungrammatical. The suggestion fixes it with minimal changes.",
    "Correct the grammar": "This phrase is not grammatically correct.",
}


def _tokens(text: str) -> list[tuple[str, int]]:
    out = []
    pos = 0
    for m in TOKEN_RE.finditer(text):
        if m.start() != pos:  # characters the pattern did not match (should not happen); keep offsets aligned
            out.append((text[pos:m.start()], pos))
        out.append((m.group(0), m.start()))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], pos))
    return out


def _norm(tok: str) -> str:
    if tok.isspace() and "\n" not in tok:
        return " "
    return tok.replace("’", "'").replace("“", '"').replace("”", '"')


def _is_word(tok: str) -> bool:
    return bool(WORD_RE.search(tok))


def _words(s: str) -> list[str]:
    return [t for t, _ in _tokens(s) if _is_word(t)]


def _punct(s: str) -> list[str]:
    return [t for t, _ in _tokens(s) if not t.isspace() and not _is_word(t)]


def _strip_punct(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s']|_", "", s.replace("’", "'"))).strip()


def classify(original: str, replacement: str, known_word=None) -> tuple[str, str, str]:
    """Return (type, title, explanation) for a single correction."""
    o, r = original.strip(), replacement.strip()
    ow, rw = [w.lower() for w in _words(o)], [w.lower() for w in _words(r)]

    def result(kind, title, explanation=None):
        return kind, title, explanation or EXPLANATIONS.get(title, "")

    if o and o.lower() == r.lower():
        return result("grammar", "Fix capitalization")
    if _strip_punct(o).lower() == _strip_punct(r).lower():
        po, pr = _punct(o), _punct(r)
        added = [p for p in pr if p not in po]
        removed = [p for p in po if p not in pr]
        if added and len(pr) > len(po):
            name = PUNCT_NAMES.get(added[0])
            title = f"Add {'an' if name and name[0] in 'aeiou' else 'a'} {name}" if name else "Add punctuation"
            return result("grammar", title, "Punctuation is missing here, which makes the sentence harder to read or incorrect.")
        if removed and len(pr) < len(po):
            name = PUNCT_NAMES.get(removed[0])
            return result("grammar", f"Remove the {name}" if name else "Remove the punctuation",
                          "This punctuation mark is not needed here.")
        return result("grammar", "Fix the punctuation", "The punctuation here is incorrect.")

    if ow != rw and "".join(ow) == "".join(rw):
        return result("grammar", "Split into two words" if len(rw) > len(ow) else "Combine the words",
                      "These words are written separately in this meaning (for example \"every day\" = each day, "
                      "\"everyday\" = ordinary)." if len(rw) > len(ow) else "This is normally written as one word.")

    sm = difflib.SequenceMatcher(a=ow, b=rw, autojunk=False)
    inserted, deleted, replaced = [], [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "insert":
            inserted += rw[j1:j2]
        elif tag == "delete":
            deleted += ow[i1:i2]
        elif tag == "replace":
            replaced.append((ow[i1:i2], rw[j1:j2]))

    if inserted and not deleted and not replaced:
        if set(inserted) <= ARTICLES:
            return result("grammar", "Add an article")
        if set(inserted) <= PREPOSITIONS:
            return result("grammar", "Add the missing word", "A preposition is missing here.")
        return result("grammar", "Add the missing word")
    if deleted and not inserted and not replaced:
        if set(deleted) <= ARTICLES:
            return result("grammar", "Remove the article")
        if len(deleted) == 1 and len(ow) >= 2 and ow.count(deleted[0]) >= 2:
            return result("grammar", "Remove the repeated word", "The same word appears twice in a row.")
        return result("grammar", "Remove the unnecessary word")
    if len(replaced) == 1 and not inserted and not deleted:
        a, b = replaced[0]
        if len(a) == 1 and len(b) == 1:
            a, b = a[0], b[0]
            if a in ARTICLES and b in ARTICLES:
                return result("grammar", "Correct the article")
            if a in PREPOSITIONS and b in PREPOSITIONS:
                return result("grammar", "Change the preposition")
            if a.replace("'", "") == b.replace("'", "").replace("’", ""):
                return result("grammar", "Fix the apostrophe", "An apostrophe is missing or misplaced (for example it's = it is, "
                              "its = belonging to it; don't, can't, the manager's report).")
            similarity = difflib.SequenceMatcher(a=a, b=b).ratio()
            known = known_word(a) if known_word else True
            if not known and similarity >= 0.6:
                return result("spelling", "Correct the spelling")
            common = len(_common_prefix(a, b))
            if common >= 2 and common >= min(len(a), len(b)) - 1:
                if a.endswith(("s", "ed", "ing")) or b.endswith(("s", "ed", "ing")) or _is_verbish(a) or _is_verbish(b):
                    return result("grammar", "Change the verb form")
                return result("grammar", "Change the word form")
            if _is_verbish(a) and _is_verbish(b):
                return result("grammar", "Change the verb form")
            if similarity >= 0.75:
                return result("spelling", "Correct the spelling")
            return result("grammar", "Correct the word choice")
    if len(ow) > 6 or len(rw) > 6:
        return result("grammar", "Rephrase for correctness")
    return result("grammar", "Correct the grammar")


VERBISH = {"is", "are", "was", "were", "be", "been", "am", "has", "have", "had", "do", "does", "did", "go", "goes",
           "went", "gone", "come", "came", "comes", "see", "saw", "seen", "make", "made", "take", "took", "taken"}


def _is_verbish(w: str) -> bool:
    return w in VERBISH


def _common_prefix(a: str, b: str) -> str:
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return a[:n]


def diff_issues(original: str, corrected: str, known_word=None) -> list[Issue]:
    """Turn the differences between ``original`` and ``corrected`` into suggestion issues."""
    if not corrected or original == corrected:
        return []
    a, b = _tokens(original), _tokens(corrected)
    sm = difflib.SequenceMatcher(a=[_norm(t) for t, _ in a], b=[_norm(t) for t, _ in b], autojunk=False)
    ops = [op for op in sm.get_opcodes() if op[0] != "equal"]
    if not ops:
        return []

    groups = [[op] for op in ops]

    def a_char(i):
        return a[i][1] if i < len(a) else len(original)

    def b_char(j):
        return b[j][1] if j < len(b) else len(corrected)

    issues = []
    for group in groups:
        i1, j1 = group[0][1], group[0][3]
        i2, j2 = group[-1][2], group[-1][4]
        # Pure whitespace changes (double spaces, trailing spaces) are not worth a card.
        if all(t.isspace() for t, _ in a[i1:i2]) and all(t.isspace() for t, _ in b[j1:j2]):
            continue
        # Insertions and edits that touch only spaces/punctuation are anchored to a neighbouring word so the
        # underline has something to sit on: "in SFT" -> "in the SFT" underlines "SFT".
        if not any(_is_word(t) for t, _ in a[i1:i2]):
            inserted_text = "".join(t for t, _ in b[j1:j2]).strip()
            starts_with_punct = bool(inserted_text) and not _is_word(inserted_text[0])
            nxt = i2 + 1 if i2 < len(a) and a[i2][0] == " " else i2
            prv = i1 - 2 if i1 >= 2 and a[i1 - 1][0] == " " else i1 - 1
            prefer_prev = starts_with_punct or any(not t.isspace() for t, _ in a[i1:i2])
            if not prefer_prev and nxt < len(a) and _is_word(a[nxt][0]):
                # Attach to the following word.
                j2 += nxt + 1 - i2
                i2 = nxt + 1
            elif prv >= 0 and _is_word(a[prv][0]):
                j1 -= i1 - prv
                i1 = prv
            elif nxt < len(a) and _is_word(a[nxt][0]):
                j2 += nxt + 1 - i2
                i2 = nxt + 1
            else:
                continue
        elif not any(_is_word(t) for t, _ in b[j1:j2]) and i1 > 0:
            # Pure deletion of words: show it together with the word before ("discussed about" -> "discussed").
            prv = i1 - 2 if i1 >= 2 and a[i1 - 1][0] == " " else i1 - 1
            if prv >= 0 and _is_word(a[prv][0]):
                j1 -= i1 - prv
                i1 = prv
        start, end = a_char(i1), a_char(i2)
        repl = corrected[b_char(j1):b_char(j2)]
        orig_text = original[start:end]
        # Trim whitespace that both sides share at the edges.
        while orig_text and repl and orig_text[-1].isspace() and repl[-1].isspace():
            orig_text, repl, end = orig_text[:-1], repl[:-1], end - 1
        while orig_text and repl and orig_text[0].isspace() and repl[0].isspace():
            orig_text, repl, start = orig_text[1:], repl[1:], start + 1
        if not orig_text or orig_text == repl or OBJECT_CHAR in orig_text or "\n" in orig_text or "\n" in repl:
            continue
        kind, title, explanation = classify(orig_text, repl, known_word)
        issues.append(Issue(start=start, end=end, type=kind, rule="LLM_PROOFREAD", message=title, title=title,
                            explanation=explanation, replacements=[repl], source="llm"))
    return issues


def _extract_json(raw: str):
    raw = (raw or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                return None
    return None


def parse_response(raw: str, original: str) -> tuple[str, list[dict]]:
    """Return (corrected_text, rewrites) from the model's JSON answer. Invalid answers give ("", [])."""
    data = _extract_json(raw)
    if not isinstance(data, dict):
        return "", []
    corrected = data.get("corrected")
    corrected = corrected if isinstance(corrected, str) else ""
    # The model must keep line structure; a rewrite of the whole paragraph is not a proofread.
    if corrected and (corrected.count("\n") != original.count("\n")
                      or difflib.SequenceMatcher(a=original, b=corrected, autojunk=False).ratio() < 0.55):
        corrected = ""
    if corrected and original[:1] != " " and corrected[:1] == " ":
        corrected = corrected.lstrip()
    # Keep the original's trailing whitespace (models often strip it).
    trail = original[len(original.rstrip()):]
    if corrected:
        corrected = corrected.rstrip() + trail
    rewrites = []
    for item in data.get("rewrites") or []:
        if not isinstance(item, dict):
            continue
        sentence = str(item.get("sentence") or "").strip()
        rewrite = str(item.get("rewrite") or "").strip()
        if not sentence or not rewrite or sentence == rewrite or len(sentence.split()) < 5:
            continue
        rewrites.append({"sentence": sentence, "rewrite": rewrite, "reason": str(item.get("reason") or "")[:300]})
    return corrected, rewrites[:3]


def rewrite_issues(text: str, rewrites: list[dict]) -> list[Issue]:
    """Sentence-level "Improve your text" suggestions, located in ``text``."""
    issues = []
    for item in rewrites:
        pos = text.find(item["sentence"])
        if pos == -1:
            continue
        issues.append(Issue(start=pos, end=pos + len(item["sentence"]), type="style", rule="LLM_REWRITE",
                            message="Improve your text", title="Improve your text",
                            explanation=item["reason"] or "This sentence can be made clearer and easier to read.",
                            replacements=[item["rewrite"]], source="llm"))
    return issues
