"""Small English lexicon used by the rule-based grammar engine."""
from __future__ import annotations

IRREGULAR = {
    # base: (past, past participle)
    "be": ("was", "been"), "begin": ("began", "begun"), "break": ("broke", "broken"), "bring": ("brought", "brought"),
    "build": ("built", "built"), "buy": ("bought", "bought"), "catch": ("caught", "caught"), "choose": ("chose", "chosen"),
    "come": ("came", "come"), "cost": ("cost", "cost"), "cut": ("cut", "cut"), "do": ("did", "done"),
    "draw": ("drew", "drawn"), "drink": ("drank", "drunk"), "drive": ("drove", "driven"), "eat": ("ate", "eaten"),
    "fall": ("fell", "fallen"), "feel": ("felt", "felt"), "find": ("found", "found"), "fly": ("flew", "flown"),
    "forget": ("forgot", "forgotten"), "get": ("got", "got"), "give": ("gave", "given"), "go": ("went", "gone"),
    "grow": ("grew", "grown"), "have": ("had", "had"), "hear": ("heard", "heard"), "hold": ("held", "held"),
    "keep": ("kept", "kept"), "know": ("knew", "known"), "lead": ("led", "led"), "leave": ("left", "left"),
    "lend": ("lent", "lent"), "let": ("let", "let"), "lose": ("lost", "lost"), "make": ("made", "made"),
    "mean": ("meant", "meant"), "meet": ("met", "met"), "pay": ("paid", "paid"), "put": ("put", "put"),
    "read": ("read", "read"), "ride": ("rode", "ridden"), "ring": ("rang", "rung"), "rise": ("rose", "risen"),
    "run": ("ran", "run"), "say": ("said", "said"), "see": ("saw", "seen"), "sell": ("sold", "sold"),
    "send": ("sent", "sent"), "set": ("set", "set"), "show": ("showed", "shown"), "sing": ("sang", "sung"),
    "sit": ("sat", "sat"), "sleep": ("slept", "slept"), "speak": ("spoke", "spoken"), "spend": ("spent", "spent"),
    "stand": ("stood", "stood"), "swim": ("swam", "swum"), "take": ("took", "taken"), "teach": ("taught", "taught"),
    "tell": ("told", "told"), "think": ("thought", "thought"), "throw": ("threw", "thrown"),
    "understand": ("understood", "understood"), "wake": ("woke", "woken"), "wear": ("wore", "worn"),
    "win": ("won", "won"), "write": ("wrote", "written"), "seek": ("sought", "sought"), "shut": ("shut", "shut"),
    "fight": ("fought", "fought"), "hide": ("hid", "hidden"), "beat": ("beat", "beaten"), "bear": ("bore", "borne"),
    "forgive": ("forgave", "forgiven"), "freeze": ("froze", "frozen"), "hang": ("hung", "hung"),
    "steal": ("stole", "stolen"), "strike": ("struck", "struck"), "undertake": ("undertook", "undertaken"),
}

REGULAR_VERBS = {
    "accept", "achieve", "add", "agree", "allow", "answer", "appear", "apply", "approve", "arrange", "arrive", "ask",
    "attach", "attend", "believe", "belong", "call", "change", "check", "clean", "close", "collect", "complete",
    "conduct", "confirm", "consider", "contain", "continue", "cook", "create", "decide", "deliver", "depend",
    "describe", "design", "develop", "discuss", "dance", "ensure", "enjoy", "explain", "finish", "follow", "happen",
    "help", "hope", "implement", "improve", "include", "increase", "inform", "inspect", "intend", "invite", "join",
    "jump", "learn", "like", "listen", "live", "look", "love", "manage", "mention", "move", "need", "offer", "open",
    "order", "organize", "own", "plan", "play", "prefer", "prepare", "present", "prevent", "print", "process",
    "produce", "provide", "publish", "reach", "receive", "recommend", "reduce", "refer", "remain", "remember",
    "remove", "repeat", "reply", "report", "request", "require", "resolve", "respond", "return", "review", "save",
    "schedule", "seem", "share", "start", "stay", "stop", "study", "submit", "suggest", "support", "talk", "test",
    "thank", "train", "travel", "try", "turn", "update", "use", "visit", "wait", "walk", "want", "watch", "work",
    "worry", "verify", "upload", "download", "contact", "complain", "explore", "realize", "notice", "rely", "carry",
}

ALL_BASE_VERBS = set(IRREGULAR) | REGULAR_VERBS


def third_person(verb: str) -> str:
    special = {"be": "is", "have": "has", "do": "does", "go": "goes"}
    if verb in special:
        return special[verb]
    if verb.endswith(("s", "sh", "ch", "x", "z", "o")):
        return verb + "es"
    if verb.endswith("y") and len(verb) > 1 and verb[-2] not in "aeiou":
        return verb[:-1] + "ies"
    return verb + "s"


def past_tense(verb: str) -> str:
    if verb in IRREGULAR:
        return IRREGULAR[verb][0]
    if verb.endswith("e"):
        return verb + "d"
    if verb.endswith("y") and len(verb) > 1 and verb[-2] not in "aeiou":
        return verb[:-1] + "ied"
    if verb in {"plan", "stop", "drop", "ship", "refer", "prefer", "submit", "admit", "commit", "occur", "jog"}:
        return verb + verb[-1] + "ed"
    return verb + "ed"


def past_participle(verb: str) -> str:
    if verb in IRREGULAR:
        return IRREGULAR[verb][1]
    return past_tense(verb)


THIRD_PERSON_FORMS = {third_person(v): v for v in ALL_BASE_VERBS}
PAST_FORMS = {past_tense(v): v for v in ALL_BASE_VERBS}
PARTICIPLE_FORMS = {past_participle(v): v for v in ALL_BASE_VERBS}
PAST_FORMS.pop("read", None)  # ambiguous: read/read
PAST_FORMS.pop("put", None)
PAST_FORMS.pop("cut", None)
PAST_FORMS.pop("set", None)
PAST_FORMS.pop("let", None)
PAST_FORMS.pop("cost", None)
PAST_FORMS.pop("shut", None)
PAST_FORMS.pop("beat", None)

# Base forms that are frequently nouns too; skip them in agreement rules to avoid false alarms.
NOUN_LIKE_VERBS = {"plan", "work", "report", "change", "process", "order", "test", "train", "call", "play", "print",
                   "return", "review", "share", "start", "support", "update", "visit", "walk", "watch", "need", "look",
                   "help", "answer", "design", "request", "schedule", "love", "cook", "dance", "check", "turn",
                   "offer", "reply", "study", "jump", "contact", "set", "cut", "cost", "put", "let", "read", "show",
                   "try", "wait", "use", "stay", "stop", "move", "close", "open", "travel", "worry", "save", "talk",
                   "drink", "fall", "ring", "run", "sleep", "swim", "wear", "win", "fly", "hope", "present", "increase"}

SINGULAR_SUBJECTS = {"he", "she", "it", "this", "that", "everyone", "everybody", "someone", "somebody", "nobody",
                     "anyone", "anybody", "each", "everything", "nothing", "something"}
PLURAL_SUBJECTS = {"we", "they", "you", "these", "those"}

PAST_TIME_MARKERS = {"yesterday", "ago", "last"}
FUTURE_TIME_MARKERS = {"tomorrow", "next"}

MODALS = {"can", "could", "will", "would", "shall", "should", "may", "might", "must"}

A_AN_EXCEPTIONS_AN = {"hour", "hours", "honest", "honestly", "honor", "honour", "honorable", "honourable", "heir",
                      "herb", "mba", "mla", "mp", "fbi", "fyi", "sms", "mri", "nda", "llm", "x-ray", "html", "hr",
                      "faq", "seo", "rfp", "rfq", "sql", "xml", "mou", "ngo", "lcd", "led", "f1", "fmcg"}
A_AN_EXCEPTIONS_A = {"one", "once", "user", "users", "unique", "university", "union", "unit", "united", "universal",
                     "uniform", "usual", "usually", "useful", "utility", "european", "euro", "eulogy", "unicorn",
                     "uranium", "ubiquitous", "usb", "ufo", "ukulele", "url", "ux", "ui", "u-turn", "use", "used",
                     "uniformly", "utensil", "eu", "one-time", "unanimous"}

PLURAL_QUANTIFIERS = {"many", "several", "few", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
                      "both", "various", "numerous", "multiple"}

SUBORDINATORS = {"because", "although", "though", "since", "unless", "whereas", "while", "if", "when", "whenever",
                 "after", "before", "until", "which"}

AUXILIARIES = {"is", "are", "was", "were", "be", "been", "being", "am", "has", "have", "had", "do", "does", "did",
               "can", "could", "will", "would", "shall", "should", "may", "might", "must", "'s", "'re", "'m"}

COUNTABLE_PLURALS_FOR_FEWER = {"people", "employees", "users", "items", "students", "customers", "errors", "mistakes",
                               "documents", "words", "pages", "days", "hours", "members", "cars", "books",
                               "participants", "applications", "requests", "issues", "files", "reports", "staff"}
