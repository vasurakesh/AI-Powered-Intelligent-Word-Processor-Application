"""Offline statistical language model (n-gram with stupid backoff).

Used for next-word prediction, word completion, sentence completion and for
ranking spelling candidates in context. Three layers are combined:

* a base model trained on the bundled professional-English corpus,
* a personal model trained on the user's own documents (their terminology),
* a document model built on the fly from the surrounding paragraphs.

The combination makes suggestions context-aware without any network access.
"""
from __future__ import annotations

import gzip
import logging
import math
import pickle
import threading
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from .text_utils import SENTENCE_END, detokenize, split_sentences, tokenize

logger = logging.getLogger("apps.ai")

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
BOS = "<s>"
BACKOFF = 0.4
PUNCT = {".", ",", ";", ":", "!", "?"}


class NGramModel:
    def __init__(self, order: int = 4):
        self.order = order
        self.counts: list[dict] = [defaultdict(Counter) for _ in range(order)]  # index n-1 => context len n-1
        self.unigrams: Counter = Counter()
        self.total = 0
        self.surface: dict[str, Counter] = defaultdict(Counter)

    # ---------------------------------------------------------------- train
    def train_text(self, text: str, weight: int = 1):
        for span in split_sentences(text):
            self.train_sentence(tokenize(span.text), weight)

    def train_sentence(self, tokens: list[str], weight: int = 1):
        if not tokens:
            return
        lowered = [BOS] + [t.lower() for t in tokens]
        for tok in tokens:
            self.surface[tok.lower()][tok] += weight
        for i in range(1, len(lowered)):
            word = lowered[i]
            self.unigrams[word] += weight
            self.total += weight
            for n in range(1, self.order):
                if i - n < 0:
                    break
                ctx = tuple(lowered[i - n:i])
                self.counts[n][ctx][word] += weight

    def finalize(self):
        """Convert to plain dicts for compact pickling and faster lookup."""
        self.counts = [dict(level) for level in self.counts]
        self.surface = {k: v.most_common(1)[0][0] for k, v in self.surface.items()}
        return self

    def surface_form(self, word: str) -> str:
        surf = self.surface.get(word)
        if isinstance(surf, Counter):
            return surf.most_common(1)[0][0] if surf else word
        return surf or word

    # ---------------------------------------------------------------- query
    def score(self, word: str, context: tuple[str, ...]) -> float:
        """Stupid-backoff score of word given a lower-cased context."""
        factor = 1.0
        ctx = context[-(self.order - 1):] if self.order > 1 else ()
        while ctx:
            followers = self.counts[len(ctx)].get(ctx)
            if followers:
                count = followers.get(word, 0)
                if count:
                    return factor * count / sum(followers.values())
            factor *= BACKOFF
            ctx = ctx[1:]
        if not self.total:
            return 0.0
        return factor * self.unigrams.get(word, 0) / self.total

    def candidates(self, context: tuple[str, ...], limit: int = 30) -> tuple[dict[str, float], int]:
        """Candidate next words with scores; also returns the matched context length."""
        ctx = context[-(self.order - 1):]
        result: dict[str, float] = {}
        matched = 0
        factor = 1.0
        while ctx:
            followers = self.counts[len(ctx)].get(ctx)
            if followers:
                total = sum(followers.values())
                if not matched:
                    matched = len(ctx)
                for word, count in followers.most_common(limit):
                    result.setdefault(word, factor * count / total)
            factor *= BACKOFF
            ctx = ctx[1:]
        return result, matched

    def known(self, word: str) -> bool:
        return word.lower() in self.unigrams

    def frequency(self, word: str) -> int:
        return self.unigrams.get(word.lower(), 0)


class CombinedModel:
    """Weighted interpolation of several n-gram models."""

    def __init__(self, models: list[tuple[NGramModel, float]]):
        self.models = [(m, w) for m, w in models if m is not None and m.total]

    def score(self, word: str, context: tuple[str, ...]) -> float:
        return sum(w * m.score(word, context) for m, w in self.models)

    def log_score(self, word: str, context: tuple[str, ...]) -> float:
        return math.log(self.score(word, context) + 1e-12)

    def frequency(self, word: str) -> int:
        return sum(m.frequency(word) for m, _ in self.models)

    def surface_form(self, word: str) -> str:
        for m, _ in self.models:
            if word in m.unigrams:
                return m.surface_form(word)
        return word

    def next_words(self, context: tuple[str, ...], limit: int = 5, prefix: str = "", min_context: int = 1,
                   exclude: set[str] | None = None) -> list[dict]:
        combined: dict[str, float] = defaultdict(float)
        best_match = 0
        for model, weight in self.models:
            cands, matched = model.candidates(context, limit=200 if prefix else 40)
            best_match = max(best_match, matched)
            for word, score in cands.items():
                combined[word] += weight * score
        if prefix:
            p = prefix.lower()
            # Word completion: also consider vocabulary entries with that prefix.
            filtered = {w: s for w, s in combined.items() if w.startswith(p) and w != p}
            if len(filtered) < limit:
                for model, weight in self.models:
                    for w in _prefix_index(model).get(p[:3], ()):
                        if w.startswith(p) and w != p and w not in filtered:
                            filtered[w] = weight * 0.05 * model.unigrams[w] / model.total
            combined = filtered
        exclude = exclude or set()
        if best_match < min_context and not prefix:
            return []
        ranked = sorted(((w, s) for w, s in combined.items() if w not in exclude and w != BOS), key=lambda kv: -kv[1])
        results = []
        for word, score in ranked:
            if word in PUNCT and prefix:
                continue
            results.append({"word": self.surface_form(word), "score": round(score, 6)})
            if len(results) >= limit:
                break
        return results

    def continue_sentence(self, context: tuple[str, ...], max_tokens: int = 14, first_word: str | None = None,
                          min_context: int = 2, min_prob: float = 0.015) -> tuple[str, float]:
        """Greedy continuation to the end of the sentence. Returns (text, confidence)."""
        ctx = list(context)
        out: list[str] = []
        confidence = 1.0
        seen = Counter()
        for step in range(max_tokens):
            if step == 0 and first_word:
                word = first_word.lower()
                prob = self.score(word, tuple(ctx))
            else:
                cands = self.next_words(tuple(ctx), limit=6, min_context=min_context if step == 0 else 1)
                cands = [c for c in cands if seen[c["word"].lower()] < 2]
                if not cands:
                    break
                word = cands[0]["word"].lower()
                prob = cands[0]["score"]
            if step == 0 and prob < min_prob:
                return "", 0.0
            confidence *= max(prob, 1e-6) ** (1 / (step + 1))
            seen[word] += 1
            out.append(self.surface_form(word))
            ctx.append(word)
            if word in SENTENCE_END:
                break
        if not out or all(t in PUNCT for t in out):
            return "", 0.0
        if out[-1] not in SENTENCE_END and len(out) < 3:
            return "", 0.0
        return detokenize(out), confidence


_PREFIX_CACHE: dict[int, dict[str, list[str]]] = {}


def _prefix_index(model: NGramModel) -> dict[str, list[str]]:
    key = id(model)
    index = _PREFIX_CACHE.get(key)
    if index is None or len(_PREFIX_CACHE) > 64:
        index = defaultdict(list)
        for word, count in model.unigrams.most_common():
            if word.isalpha() and len(word) > 2:
                index[word[:3]].append(word)
        index = dict(index)
        if len(_PREFIX_CACHE) > 64:
            _PREFIX_CACHE.clear()
        _PREFIX_CACHE[key] = index
    return index


# ----------------------------------------------------------------- base model
_base_lock = threading.Lock()
_base_model: NGramModel | None = None


def corpus_files() -> list[Path]:
    return sorted((DATA_DIR / "corpus").glob("*.txt"))


def build_base_model() -> NGramModel:
    from .corpus_templates import generated_sentences

    model = NGramModel(order=4)
    for path in corpus_files():
        model.train_text(path.read_text(encoding="utf-8"))
    for sentence in generated_sentences():
        model.train_sentence(tokenize(sentence))
    return model.finalize()


def base_model_path() -> Path:
    from django.conf import settings

    return Path(settings.MEDIA_ROOT) / "models" / "base_ngram.pkl.gz"


def get_base_model() -> NGramModel:
    global _base_model
    if _base_model is not None:
        return _base_model
    with _base_lock:
        if _base_model is None:
            path = base_model_path()
            if path.exists():
                try:
                    with gzip.open(path, "rb") as fh:
                        _base_model = pickle.load(fh)
                except Exception:
                    logger.warning("Could not load cached base model; rebuilding", exc_info=True)
            if _base_model is None:
                _base_model = build_base_model()
    return _base_model


def save_base_model(model: NGramModel):
    path = base_model_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wb") as fh:
        pickle.dump(model, fh, protocol=pickle.HIGHEST_PROTOCOL)


# ------------------------------------------------------------- personal model
def personal_model_path(user_id: int) -> Path:
    from django.conf import settings

    return Path(settings.MEDIA_ROOT) / "models" / f"user_{int(user_id)}.pkl.gz"


_personal_cache: dict[int, tuple[float, NGramModel]] = {}


def get_personal_model(user_id: int | None) -> NGramModel | None:
    if not user_id:
        return None
    path = personal_model_path(user_id)
    if not path.exists():
        return None
    mtime = path.stat().st_mtime
    cached = _personal_cache.get(user_id)
    if cached and cached[0] == mtime:
        return cached[1]
    try:
        with gzip.open(path, "rb") as fh:
            model = pickle.load(fh)
    except Exception:
        logger.warning("Could not load personal model for user %s", user_id, exc_info=True)
        return None
    if len(_personal_cache) > 256:
        _personal_cache.clear()
    _personal_cache[user_id] = (mtime, model)
    return model


def train_personal_model(user_id: int, texts: list[str]) -> NGramModel:
    model = NGramModel(order=4)
    for text in texts:
        model.train_text(text)
    model.finalize()
    path = personal_model_path(user_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wb") as fh:
        pickle.dump(model, fh, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(path)
    _personal_cache.pop(user_id, None)
    return model


@lru_cache(maxsize=512)
def document_model(context_text: str) -> NGramModel:
    model = NGramModel(order=4)
    model.train_text(context_text)
    return model.finalize()


def combined_model(user_id: int | None = None, context_text: str = "") -> CombinedModel:
    models: list[tuple[NGramModel, float]] = [(get_base_model(), 1.0)]
    personal = get_personal_model(user_id)
    if personal is not None:
        models.append((personal, 1.5))
    if context_text and len(context_text) > 40:
        models.append((document_model(context_text[-6000:]), 2.0))
    return CombinedModel(models)
