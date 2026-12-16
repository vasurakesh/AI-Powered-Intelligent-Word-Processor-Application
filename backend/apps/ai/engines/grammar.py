"""Rule-based grammar, punctuation and style checker (fully offline).

Each rule receives the sentence text with its absolute offset and yields
``Issue`` objects. Rules are intentionally conservative: a missed error is
better than a stream of false alarms while the user types.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterable

from . import lexicon as lx
from .issues import Issue
from .text_utils import Span, match_case, split_sentences

TOKEN = re.compile(r"[A-Za-zÀ-ɏ]+(?:['’][A-Za-z]+)*|\d+(?:[.,]\d+)*|[^\sA-Za-z\d]")


@dataclass
class Tok:
    text: str
    start: int
    end: int

    @property
    def low(self) -> str:
        return self.text.lower().replace("’", "'")

    @property
    def is_word(self) -> bool:
        return self.text[:1].isalpha()


def toks(sentence: str, offset: int) -> list[Tok]:
    return [Tok(m.group(0), m.start() + offset, m.end() + offset) for m in TOKEN.finditer(sentence)]


def words(tokens: list[Tok]) -> list[Tok]:
    return [t for t in tokens if t.is_word]


Rule = Callable[[str, int, list[Tok], dict], Iterable[Issue]]
RULES: list[tuple[str, Rule]] = []


def rule(category: str):
    def register(fn: Rule):
        RULES.append((category, fn))
        return fn
    return register


def _issue(t_start, t_end, kind, rule_id, message, explanation, replacements):
    return Issue(start=t_start, end=t_end, type=kind, rule=rule_id, message=message, explanation=explanation,
                 replacements=[r for r in replacements if r is not None])


# ============================================================ grammar rules
@rule("grammar")
def repeated_words(sentence, offset, tokens, ctx):
    ws = words(tokens)
    for a, b in zip(ws, ws[1:]):
        if a.low == b.low and a.low not in {"had", "that", "is", "do"} and b.start - a.end <= 2:
            yield _issue(a.start, b.end, "grammar", "REPEATED_WORD", f"Repeated word: “{a.text} {b.text}”",
                         "The same word appears twice in a row. Remove one of them.", [a.text])


@rule("grammar")
def article_a_an(sentence, offset, tokens, ctx):
    for i, tok in enumerate(tokens[:-1]):
        if tok.low not in {"a", "an"}:
            continue
        nxt = tokens[i + 1]
        if not nxt.is_word and not nxt.text[0].isdigit():
            continue
        word = nxt.low
        if word.isdigit():
            vowel_sound = word.startswith(("8", "11", "18"))
        elif word in lx.A_AN_EXCEPTIONS_AN:
            vowel_sound = True
        elif word in lx.A_AN_EXCEPTIONS_A or word.startswith(("uni", "use", "eu", "ewe", "one")):
            vowel_sound = False
        elif nxt.text.isupper() and len(nxt.text) <= 5:
            vowel_sound = nxt.text[0] in "AEFHILMNORSX"
        else:
            vowel_sound = word[0] in "aeiou"
        if tok.low == "a" and vowel_sound:
            yield _issue(tok.start, tok.end, "grammar", "A_AN", "Use “an” before a vowel sound",
                         f"“{nxt.text}” begins with a vowel sound, so the article should be “an”.",
                         [match_case(tok.text, "an")])
        elif tok.low == "an" and not vowel_sound:
            yield _issue(tok.start, tok.end, "grammar", "A_AN", "Use “a” before a consonant sound",
                         f"“{nxt.text}” begins with a consonant sound, so the article should be “a”.",
                         [match_case(tok.text, "a")])


@rule("grammar")
def lowercase_i(sentence, offset, tokens, ctx):
    for tok in tokens:
        if tok.text in {"i", "i'm", "i've", "i'll", "i'd", "i’m", "i’ve", "i’ll", "i’d"}:
            yield _issue(tok.start, tok.end, "grammar", "LOWERCASE_I", "The pronoun “I” is always capitalised",
                         "Write the personal pronoun as a capital letter.", ["I" + tok.text[1:]])


@rule("grammar")
def sentence_capital(sentence, offset, tokens, ctx):
    ws = words(tokens)
    if not ws or ctx.get("kind") == "listItem" and len(ws) < 4:
        return
    first = ws[0]
    leading = sentence[: first.start - offset]
    if leading.strip() and not re.fullmatch(r"[\s\"'“‘(\[-]*", leading):
        return
    if first.text[0].islower() and not re.match(r"^(e\.g|i\.e|etc|iphone|ipad|ebay|www)", first.low):
        yield _issue(first.start, first.end, "grammar", "SENTENCE_CAPITAL", "Start the sentence with a capital letter",
                     "The first word of a sentence should begin with an uppercase letter.",
                     [first.text[0].upper() + first.text[1:]])


BE_FIX_SINGULAR = {"are": "is", "were": "was", "have": "has", "do": "does", "don't": "doesn't", "dont": "doesn't"}
BE_FIX_PLURAL = {"is": "are", "was": "were", "has": "have", "does": "do", "doesn't": "don't", "am": "are"}
I_FIX = {"is": "am", "are": "am", "has": "have", "does": "do", "doesn't": "don't", "were": "was"}


@rule("grammar")
def subject_verb_agreement(sentence, offset, tokens, ctx):
    ws = words(tokens)
    for i, (subj, verb) in enumerate(zip(ws, ws[1:])):
        if verb.start - subj.end > 2:
            continue
        s, v = subj.low, verb.low
        prev = ws[i - 1].low if i > 0 else ""
        if prev in {"that", "which", "who", "if", "whether", "of", "to", "and", "or", "than", "as", "about"}:
            # e.g. "the files that this produces", avoid relative-clause false alarms
            if s in {"this", "that"}:
                continue
        fix = None
        explanation = ""
        if s in lx.SINGULAR_SUBJECTS and v in BE_FIX_SINGULAR:
            if s in {"that", "this"} and prev not in {"", ".", ",", "and", "but", "so"}:
                continue
            if s == "you":
                continue
            fix = BE_FIX_SINGULAR[v]
            explanation = f"“{subj.text}” is a singular subject, so the verb should be singular."
        elif s in lx.PLURAL_SUBJECTS and v in BE_FIX_PLURAL:
            fix = BE_FIX_PLURAL[v]
            if s == "you" and v == "was":
                fix = "were"
            explanation = f"“{subj.text}” is a plural subject, so the verb should be plural."
        elif s == "i" and v in I_FIX:
            fix = I_FIX[v]
            explanation = "With the subject “I” use “am”, “have”, “do” or “was”."
        elif s in {"he", "she", "it"} and v in lx.ALL_BASE_VERBS and v not in {"be"} and v not in lx.MODALS:
            # "he go" -> "he goes" (only when not preceded by a modal / auxiliary like "did", "to")
            if prev in lx.MODALS or prev in {"did", "does", "do", "let", "make", "help", "to", "will", "would", "should",
                                             "can", "could", "might", "must", "may", "shall"}:
                continue
            fix = lx.third_person(v)
            explanation = f"With “{subj.text}” the present-tense verb needs the third-person form “{fix}”."
        elif s in {"they", "we", "you", "i"} and v in lx.THIRD_PERSON_FORMS and v not in {"is", "has", "does", "was"}:
            base = lx.THIRD_PERSON_FORMS[v]
            if base in lx.NOUN_LIKE_VERBS and v.endswith("s") and s == "you":
                continue
            fix = base
            explanation = f"With “{subj.text}” use the base form of the verb “{base}”."
        if fix:
            yield _issue(verb.start, verb.end, "grammar", "SUBJECT_VERB_AGREEMENT", "Subject-verb agreement error",
                         explanation, [match_case(verb.text, fix)])


@rule("grammar")
def there_is_plural(sentence, offset, tokens, ctx):
    ws = words(tokens)
    for i in range(len(ws) - 2):
        if ws[i].low == "there" and ws[i + 1].low in {"is", "was"} and ws[i + 2].low in lx.PLURAL_QUANTIFIERS:
            fix = "are" if ws[i + 1].low == "is" else "were"
            yield _issue(ws[i + 1].start, ws[i + 1].end, "grammar", "THERE_IS_PLURAL", "Use a plural verb",
                         f"“{ws[i + 2].text}” introduces a plural noun, so use “there {fix}”.",
                         [match_case(ws[i + 1].text, fix)])


@rule("grammar")
def modal_verb_form(sentence, offset, tokens, ctx):
    ws = words(tokens)
    for a, b in zip(ws, ws[1:]):
        if a.low in lx.MODALS or a.low in {"did", "didn't", "does", "doesn't", "do", "don't", "to"}:
            v = b.low
            base = None
            if v in lx.PAST_FORMS and v not in lx.ALL_BASE_VERBS:
                base = lx.PAST_FORMS[v]
            elif v in lx.THIRD_PERSON_FORMS and v not in {"is", "has", "was", "does"}:
                base = lx.THIRD_PERSON_FORMS[v]
                if a.low == "to" and base in lx.NOUN_LIKE_VERBS:
                    base = None  # "to reports" is rare but "according to plans" is common
            elif a.low != "to" and v.endswith("ing") and v[:-3] in lx.ALL_BASE_VERBS and a.low in lx.MODALS:
                base = v[:-3]
            if a.low == "to" and v in lx.PAST_FORMS and b.low in {"used", "supposed"}:
                base = None
            if base and a.low == "to" and v in lx.PARTICIPLE_FORMS and v.endswith("ed"):
                # "to be used", "to the attached" etc. are fine; only flag clear irregular pasts
                if v not in {"went", "came", "wrote", "took", "gave", "saw", "did", "ate", "spoke", "sent", "made"}:
                    base = None
            if base:
                label = "the infinitive" if a.low == "to" else f"“{a.text}”"
                yield _issue(b.start, b.end, "grammar", "VERB_FORM_AFTER_MODAL", "Use the base form of the verb",
                             f"After {label} the verb should be in its base form: “{base}”.",
                             [match_case(b.text, base)])


@rule("grammar")
def tense_with_time_marker(sentence, offset, tokens, ctx):
    ws = words(tokens)
    lows = [w.low for w in ws]
    has_past = "yesterday" in lows or "ago" in lows or any(
        lows[i] == "last" and i + 1 < len(lows) and lows[i + 1] in {"week", "month", "year", "night", "monday", "tuesday",
                                                                   "wednesday", "thursday", "friday", "saturday", "sunday"}
        for i in range(len(lows)))
    has_future = "tomorrow" in lows or any(
        lows[i] == "next" and i + 1 < len(lows) and lows[i + 1] in {"week", "month", "year", "monday", "tuesday",
                                                                   "wednesday", "thursday", "friday"} for i in range(len(lows)))
    subjects = {"i", "we", "they", "you", "he", "she", "it"}
    for i in range(len(ws) - 1):
        subj, verb = ws[i], ws[i + 1]
        if subj.low not in subjects:
            continue
        v = verb.low
        if has_past and not has_future:
            base = None
            if v in lx.ALL_BASE_VERBS and v not in {"be", "have", "do"} and v not in lx.NOUN_LIKE_VERBS:
                base = v
            if v in {"go", "come", "meet", "send", "write", "see", "take", "give", "make", "buy", "attend", "visit",
                     "complete", "submit", "finish", "call", "receive", "arrive"}:
                base = v
            if v in lx.THIRD_PERSON_FORMS and v not in {"is", "has", "does"}:
                base = lx.THIRD_PERSON_FORMS[v]
            if base:
                fix = lx.past_tense(base)
                yield _issue(verb.start, verb.end, "grammar", "TENSE_PAST_MARKER", "Verb tense does not match the time",
                             "The sentence refers to the past (e.g. “yesterday”, “last week”, "
                             f"“ago”), so use the past tense “{fix}”.", [match_case(verb.text, fix)])
            elif v in {"have", "has"} and i + 2 < len(ws) and ws[i + 2].low in lx.PARTICIPLE_FORMS and "ago" in lows:
                part = ws[i + 2]
                base2 = lx.PARTICIPLE_FORMS[part.low]
                fix = lx.past_tense(base2)
                yield _issue(verb.start, part.end, "grammar", "PERFECT_WITH_PAST_TIME",
                             "Present perfect does not combine with a finished past time",
                             "Use the simple past with expressions such as “ago” or “yesterday”.",
                             [match_case(verb.text, fix)])
        elif has_future and not has_past:
            if v in lx.PAST_FORMS and v not in lx.ALL_BASE_VERBS and v not in {"was", "were", "had"}:
                base = lx.PAST_FORMS[v]
                yield _issue(verb.start, verb.end, "grammar", "TENSE_FUTURE_MARKER", "Verb tense does not match the time",
                             "The sentence refers to the future (e.g. “tomorrow”, “next week”), "
                             f"so use “will {base}”.", [f"will {base}"])


PREPOSITION_FIXES = [
    (r"\bdiscuss(?:ed|es|ing)? about\b", lambda m: m.group(0).rsplit(" ", 1)[0], "“Discuss” takes a direct object; “about” is not needed."),
    (r"\bdepend(?:s|ed|ing)? (?:of|from)\b", lambda m: m.group(0).rsplit(" ", 1)[0] + " on", "The verb “depend” is followed by “on”."),
    (r"\bmarried with\b", lambda m: "married to", "We say “married to” someone."),
    (r"\binterested (?:on|for|about)\b", lambda m: "interested in", "“Interested” is followed by “in”."),
    (r"\bafraid from\b", lambda m: "afraid of", "“Afraid” is followed by “of”."),
    (r"\bresponsible of\b", lambda m: "responsible for", "“Responsible” is followed by “for”."),
    (r"\bcapable to\b", lambda m: "capable of", "“Capable” is followed by “of” + -ing."),
    (r"\barriv(?:e|ed|es|ing) to\b", lambda m: m.group(0).rsplit(" ", 1)[0] + " at", "We arrive “at” a place (or “in” a city), not “to”."),
    (r"\bangry on\b", lambda m: "angry with", "We are angry “with” a person or “about” a thing."),
    (r"\bexplain(?:ed|s)? me\b", lambda m: m.group(0).rsplit(" ", 1)[0] + " to me", "“Explain” needs “to” before the person."),
    (r"\blisten(?:ed|s|ing)?(?= (?:music|the radio|songs))", lambda m: m.group(0) + " to", "“Listen” is followed by “to”."),
    (r"\b(?:in|at)(?= (?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b)", lambda m: "on", "Use “on” with days of the week."),
    (r"\b(?:on|at)(?= (?:January|February|March|April|June|July|August|September|October|November|December)\b(?! \d))", lambda m: "in", "Use “in” with months."),
    (r"\b(?:on|at)(?= (?:19|20)\d\d\b)", lambda m: "in", "Use “in” with years."),
    (r"\bin(?= \d{1,2}(?::\d\d)? ?(?:o'clock|am|pm|a\.m\.|p\.m\.))", lambda m: "at", "Use “at” with clock times."),
    (r"\bcomply to\b", lambda m: "comply with", "“Comply” is followed by “with”."),
    (r"\bsimilar with\b", lambda m: "similar to", "“Similar” is followed by “to”."),
    (r"\bconsist(?:s|ed)? from\b", lambda m: m.group(0).rsplit(" ", 1)[0] + " of", "“Consist” is followed by “of”."),
    (r"\bemphasi[sz]e(?:s|d)? on\b", lambda m: m.group(0).rsplit(" ", 1)[0], "“Emphasise” takes a direct object (or use “place emphasis on”)."),
    (r"\bopposite to\b", lambda m: "opposite", "Use “opposite” or “the opposite of”."),
    (r"\bsuperior than\b", lambda m: "superior to", "“Superior” is followed by “to”."),
    (r"\bprefer(?:s|red)? (\w+) than\b", lambda m: m.group(0)[:-4] + "to", "We prefer one thing “to” another."),
]


@rule("grammar")
def wrong_preposition(sentence, offset, tokens, ctx):
    for pattern, fixer, explanation in PREPOSITION_FIXES:
        for m in re.finditer(pattern, sentence, flags=re.IGNORECASE):
            fix = fixer(m)
            if fix.strip().lower() == m.group(0).strip().lower():
                continue
            yield _issue(m.start() + offset, m.end() + offset, "grammar", "PREPOSITION", "Incorrect preposition",
                         explanation, [match_case(m.group(0), fix)])


CONFUSED_PATTERNS = [
    (r"\b(could|should|would|must|might) of\b", lambda m: f"{m.group(1)} have", "grammar", "COULD_OF",
     "“of” is not a verb; the correct form is “have” (often heard as “-’ve”)."),
    (r"\balot\b", lambda m: "a lot", "spelling", "ALOT", "“A lot” is always written as two words."),
    (r"\birregardless\b", lambda m: "regardless", "grammar", "IRREGARDLESS", "“Irregardless” is non-standard; use “regardless”."),
    (r"\b(more|less|better|worse|greater|higher|lower|faster|slower|rather|other|larger|smaller|easier|harder) then\b",
     lambda m: f"{m.group(1)} than", "grammar", "THEN_THAN", "Use “than” for comparisons and “then” for time."),
    (r"\byour welcome\b", lambda m: "you're welcome", "grammar", "YOUR_WELCOME", "“You’re” is the short form of “you are”."),
    (r"\bits (a|an|been|not|going|important|time|clear|possible|likely|necessary|very|also|only|true|easy|difficult|my|our|your)\b",
     lambda m: f"it's {m.group(1)}", "grammar", "ITS_ITS", "“It’s” means “it is” or “it has”; “its” is possessive."),
    (r"\bit's (own|purpose|value|users|members|customers|employees|performance|own)\b", lambda m: f"its {m.group(1)}",
     "grammar", "ITS_ITS", "Use the possessive “its” (no apostrophe)."),
    (r"\btheir (is|are|was|were)\b", lambda m: f"there {m.group(1)}", "grammar", "THEIR_THERE",
     "Use “there” to say something exists; “their” means belonging to them."),
    (r"\btheir (going|coming|doing|working|being|not|already|still|also|always|never|getting|making|taking|looking|trying|"
     r"planning|waiting|sending|leaving|ready|right|correct|late|here|welcome|sure|able)\b",
     lambda m: f"they're {m.group(1)}", "grammar", "THEIR_THEYRE",
     "“They’re” is the short form of “they are”; “their” means belonging to them."),
    (r"\b(to|will|can|may|might|could|would|should|must|not) loose\b", lambda m: f"{m.group(1)} lose", "spelling", "LOOSE_LOSE",
     "“Lose” means to misplace or fail to win; “loose” means not tight."),
    (r"\b(an|the|a positive|a negative|no|any|side|the overall|significant|an adverse) affect\b",
     lambda m: m.group(0)[:-6] + "effect", "spelling", "AFFECT_EFFECT", "“Effect” is the noun; “affect” is usually the verb."),
    (r"\b(will|would|can|could|may|might|to|not) effect (?=the|our|your|their|his|her|its|my)\b",
     lambda m: f"{m.group(1)} affect ", "spelling", "AFFECT_EFFECT", "“Affect” is the verb meaning to influence."),
    (r"\bless (" + "|".join(lx.COUNTABLE_PLURALS_FOR_FEWER) + r")\b", lambda m: f"fewer {m.group(1)}", "grammar", "LESS_FEWER",
     "Use “fewer” with countable nouns and “less” with uncountable ones."),
    (r"\b(each|every) (\w+) (are|have)\b", lambda m: f"{m.group(1)} {m.group(2)} {'is' if m.group(3) == 'are' else 'has'}",
     "grammar", "EACH_SINGULAR", "“Each” and “every” take a singular verb."),
    (r"\b(much) (people|employees|users|students|documents|issues|problems|things|days|items)\b",
     lambda m: f"many {m.group(2)}", "grammar", "MUCH_MANY", "Use “many” with countable plural nouns."),
    (r"\b(informations|advices|equipments|furnitures|feedbacks|softwares|researches|knowledges|luggages|staffs)\b",
     lambda m: m.group(1)[:-1], "grammar", "UNCOUNTABLE_PLURAL", "This noun is uncountable and has no plural form."),
    (r"\bthe both\b", lambda m: "both", "grammar", "THE_BOTH", "Use “both” without “the”."),
    (r"\b(am|is|are) agree\b", lambda m: "agree" if m.group(1) != "is" else "agrees", "grammar", "BE_AGREE",
     "“Agree” is a verb, so it does not need “am/is/are”."),
    (r"\bmost (\w+est)\b", lambda m: m.group(1), "grammar", "DOUBLE_SUPERLATIVE", "Do not combine “most” with an -est adjective."),
    (r"\bmore (better|worse|easier|faster|bigger|smaller|higher|lower|cheaper)\b", lambda m: m.group(1), "grammar",
     "DOUBLE_COMPARATIVE", "Do not combine “more” with a comparative adjective."),
]


@rule("grammar")
def confused_words(sentence, offset, tokens, ctx):
    for pattern, fixer, kind, rule_id, explanation in CONFUSED_PATTERNS:
        for m in re.finditer(pattern, sentence, flags=re.IGNORECASE):
            fix = fixer(m)
            yield _issue(m.start() + offset, m.start() + offset + len(m.group(0).rstrip()), kind, rule_id,
                         "Commonly confused words" if kind == "grammar" else "Possible spelling mistake", explanation,
                         [match_case(m.group(0), fix.rstrip())])
    # one of the X are -> is
    for m in re.finditer(r"\bone of the (\w+s) (are|have|were)\b", sentence, flags=re.IGNORECASE):
        verb_start = m.start(2) + offset
        fix = {"are": "is", "have": "has", "were": "was"}[m.group(2).lower()]
        yield _issue(verb_start, verb_start + len(m.group(2)), "grammar", "ONE_OF_PLURAL", "Subject-verb agreement error",
                     "The subject is “one”, which is singular, so the verb should be singular.", [fix])


@rule("grammar")
def sentence_fragment(sentence, offset, tokens, ctx):
    ws = words(tokens)
    if len(ws) < 3 or ctx.get("kind") in {"heading", "listItem", "tableCell"}:
        return
    if not sentence.rstrip().endswith((".", "!", "?")):
        return
    first = ws[0].low
    lows = {w.low for w in ws}
    if first in lx.SUBORDINATORS and "," not in sentence and len(ws) <= 12:
        yield _issue(ws[0].start, offset + len(sentence.rstrip()), "grammar", "FRAGMENT", "Possible sentence fragment",
                     f"A sentence starting with “{ws[0].text}” usually needs a main clause, e.g. "
                     "“Because it rained, the event was cancelled.” Join it to the previous or next sentence.", [])
        return
    has_verb = bool(lows & lx.AUXILIARIES) or any(
        w in lx.ALL_BASE_VERBS or w in lx.THIRD_PERSON_FORMS or w in lx.PAST_FORMS or w.endswith(("ed", "es")) or
        (w.endswith("s") and w[:-1] in lx.ALL_BASE_VERBS) for w in lows)
    # An infinitive ("to push", "to see") usually means the verb is simply not in our lexicon.
    has_verb = has_verb or bool(re.search(r"\bto [a-z]{2,}\b", sentence, flags=re.IGNORECASE))
    if not has_verb and len(ws) >= 4 and not any(w.endswith("ing") for w in lows):
        yield _issue(ws[0].start, offset + len(sentence.rstrip()), "grammar", "FRAGMENT", "Possible sentence fragment",
                     "This sentence does not seem to contain a verb. Check that it expresses a complete thought.", [])


# ======================================================== punctuation rules
@rule("grammar")
def punctuation_spacing(sentence, offset, tokens, ctx):
    for m in re.finditer(r"(?<=\w) +([,.;:!?])(?!\w)", sentence):
        yield _issue(m.start() + offset, m.end() + offset, "grammar", "SPACE_BEFORE_PUNCT", "Remove the space before punctuation",
                     "Punctuation marks follow the preceding word directly, without a space.", [m.group(1)])
    for m in re.finditer(r"([,;:])(?=[A-Za-z])", sentence):
        # skip URLs, times and numbers
        before = sentence[max(0, m.start() - 6):m.start()]
        if "http" in before or "www" in before:
            continue
        yield _issue(m.start() + offset, m.end() + offset, "grammar", "SPACE_AFTER_PUNCT", "Add a space after punctuation",
                     "Put a space after commas, semicolons and colons.", [m.group(1) + " "])
    for m in re.finditer(r"(?<=[a-z])\.(?=[A-Z][a-z])", sentence):
        yield _issue(m.start() + offset, m.end() + offset, "grammar", "SPACE_AFTER_PUNCT", "Add a space after the full stop",
                     "Start the next sentence after a space.", [". "])
    for m in re.finditer(r"([!?,;:])\1+|(?<!\.)\.\.(?!\.)", sentence):
        yield _issue(m.start() + offset, m.end() + offset, "grammar", "DOUBLE_PUNCT", "Repeated punctuation",
                     "Use a single punctuation mark (or an ellipsis “…” if you intended one).", [m.group(0)[0]])
    for m in re.finditer(r"(?<=\S)  +(?=\S)", sentence):
        yield _issue(m.start() + offset, m.end() + offset, "style", "MULTIPLE_SPACES", "Multiple spaces",
                     "Use a single space between words.", [" "])


@rule("grammar")
def missing_comma_after_intro(sentence, offset, tokens, ctx):
    m = re.match(r"\s*(However|Therefore|Moreover|Furthermore|Additionally|Consequently|Meanwhile|Nevertheless|"
                 r"Unfortunately|Fortunately|In addition|In conclusion|In summary|For example|For instance|As a result|"
                 r"On the other hand|In fact|Finally|Firstly|Secondly|Lastly|Hence|Thus|Otherwise)(?=\s+\w)", sentence)
    if m:
        end = m.end(1)
        yield _issue(m.start(1) + offset, end + offset, "grammar", "COMMA_AFTER_INTRO",
                     "Add a comma after the introductory word or phrase",
                     f"Introductory words such as “{m.group(1)}” are normally followed by a comma.",
                     [m.group(1) + ","])


@rule("grammar")
def missing_end_punctuation(sentence, offset, tokens, ctx):
    if not ctx.get("is_last_sentence") or not ctx.get("block_complete"):
        return
    if ctx.get("kind") not in {None, "paragraph"}:
        return
    stripped = sentence.rstrip()
    ws = words(tokens)
    if len(ws) >= 6 and stripped and stripped[-1] not in ".!?:;\"'”)…":
        last = ws[-1]
        yield _issue(last.start, last.end, "grammar", "MISSING_END_PUNCT", "Missing punctuation at the end of the sentence",
                     "Complete sentences end with a full stop, question mark or exclamation mark.", [last.text + "."])


# ============================================================== style rules
WORDY = {
    "in order to": "to", "due to the fact that": "because", "at this point in time": "now", "in the event that": "if",
    "a large number of": "many", "for the purpose of": "for", "with regard to": "about", "in regard to": "about",
    "in spite of the fact that": "although", "despite the fact that": "although", "is able to": "can",
    "are able to": "can", "make a decision": "decide", "made a decision": "decided", "take into consideration": "consider",
    "at the present time": "currently", "in the near future": "soon", "prior to": "before", "subsequent to": "after",
    "in close proximity to": "near", "has the ability to": "can", "have the ability to": "can",
    "on a daily basis": "daily", "on a regular basis": "regularly", "on a weekly basis": "weekly",
    "a majority of": "most", "until such time as": "until", "in the process of": "", "it is important to note that": "",
    "the reason why is because": "because", "each and every": "every", "first and foremost": "first",
    "give consideration to": "consider", "conduct an investigation": "investigate", "in a timely manner": "promptly",
    "with the exception of": "except", "by means of": "by", "in the amount of": "for", "at all times": "always",
}
REDUNDANT = {
    "return back": "return", "revert back": "revert", "repeat again": "repeat", "past history": "history",
    "end result": "result", "free gift": "gift", "advance planning": "planning", "close proximity": "proximity",
    "very unique": "unique", "absolutely essential": "essential", "completely finished": "finished",
    "future plans": "plans", "final outcome": "outcome", "basic fundamentals": "fundamentals", "join together": "join",
    "new innovation": "innovation", "unexpected surprise": "surprise", "added bonus": "bonus", "true fact": "fact",
    "collaborate together": "collaborate", "mutual cooperation": "cooperation", "postpone until later": "postpone",
    "still remains": "remains", "reply back": "reply", "cancel out": "cancel", "combine together": "combine",
}
INFORMAL = {
    "gonna": "going to", "wanna": "want to", "gotta": "have to", "kinda": "kind of", "sorta": "sort of",
    "dunno": "don't know", "yeah": "yes", "nope": "no", "ok": "acceptable", "okay": "acceptable", "guys": "everyone",
    "stuff": "material", "things like that": "similar items", "lots of": "many", "a bunch of": "several",
    "tons of": "many", "pretty much": "largely", "asap": "as soon as possible", "thx": "thanks", "pls": "please",
    "plz": "please", "u": "you", "ur": "your", "coz": "because", "cuz": "because",
}
WEAK_INTENSIFIERS = ["very very", "really really", "really very", "extremely very", "quite very"]


@rule("style")
def wordy_phrases(sentence, offset, tokens, ctx):
    low = sentence.lower()
    for phrase, better in WORDY.items():
        for m in re.finditer(r"\b" + re.escape(phrase) + r"\b", low):
            original = sentence[m.start():m.end()]
            repl = match_case(original, better) if better else ""
            yield _issue(m.start() + offset, m.end() + offset, "style", "WORDY", "Wordy phrase",
                         f"“{original}” can be expressed more concisely" + (f" as “{better}”." if better else " or removed."),
                         [repl])


@rule("style")
def redundancy(sentence, offset, tokens, ctx):
    low = sentence.lower()
    for phrase, better in REDUNDANT.items():
        for m in re.finditer(r"\b" + re.escape(phrase) + r"\b", low):
            original = sentence[m.start():m.end()]
            yield _issue(m.start() + offset, m.end() + offset, "style", "REDUNDANCY", "Redundant expression",
                         f"“{original}” repeats an idea; “{better}” says the same thing.",
                         [match_case(original, better)])
    for phrase in WEAK_INTENSIFIERS:
        for m in re.finditer(r"\b" + re.escape(phrase) + r"\b", low):
            original = sentence[m.start():m.end()]
            yield _issue(m.start() + offset, m.end() + offset, "style", "INTENSIFIER", "Repeated intensifier",
                         "Doubling intensifiers weakens the writing; use a single, stronger word.",
                         [match_case(original, original.split()[0])])


@rule("style")
def informal_language(sentence, offset, tokens, ctx):
    if not ctx.get("formal", True):
        return
    low = sentence.lower()
    for word, better in INFORMAL.items():
        for m in re.finditer(r"(?<![\w'])" + re.escape(word) + r"(?![\w'])", low):
            original = sentence[m.start():m.end()]
            if word == "u" and original == "U":
                continue
            yield _issue(m.start() + offset, m.end() + offset, "style", "INFORMAL", "Informal language",
                         f"“{original}” is informal. In professional writing consider “{better}”.",
                         [match_case(original, better)])


@rule("style")
def passive_voice(sentence, offset, tokens, ctx):
    if not ctx.get("style_passive", True):
        return
    ws = words(tokens)
    be = {"is", "are", "was", "were", "be", "been", "being"}
    for a, b in zip(ws, ws[1:]):
        if a.low in be and (b.low in lx.PARTICIPLE_FORMS and b.low not in lx.ALL_BASE_VERBS) and b.low.endswith(("ed", "en", "wn", "ht", "ne", "lt", "nt")):
            if b.low in {"interested", "pleased", "tired", "married", "located", "based", "supposed", "used",
                         "required", "concerned", "involved", "excited", "satisfied", "worried", "scheduled",
                         "requested", "advised", "expected", "attached", "enclosed", "situated", "seen", "done"}:
                continue
            yield _issue(a.start, b.end, "style", "PASSIVE_VOICE", "Passive voice",
                         "Passive constructions can hide who performs the action. Consider an active sentence "
                         "(e.g. “The team completed the work” instead of “The work was completed”).", [])
            break


@rule("style")
def long_sentence(sentence, offset, tokens, ctx):
    ws = words(tokens)
    if len(ws) > 40:
        yield _issue(ws[0].start, ws[min(4, len(ws) - 1)].end, "style", "LONG_SENTENCE", "Very long sentence",
                     f"This sentence has {len(ws)} words. Sentences over 40 words are hard to read; consider splitting it.", [])


# ================================================================== driver
def check_grammar(text: str, context: dict | None = None, enabled_categories: set[str] | None = None) -> list[Issue]:
    context = context or {}
    enabled = enabled_categories or {"grammar", "style"}
    issues: list[Issue] = []
    sentences: list[Span] = split_sentences(text)
    for index, span in enumerate(sentences):
        ctx = dict(context)
        ctx["is_last_sentence"] = index == len(sentences) - 1
        tokens = toks(span.text, span.start)
        for category, fn in RULES:
            if category not in enabled:
                continue
            for issue in fn(span.text, span.start, tokens, ctx):
                issue.sentence = span.text
                issue.sentence_start = span.start
                issues.append(issue)
    return issues
