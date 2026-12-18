"""AI orchestration: chooses providers, applies settings, caches and logs.

Every public method is synchronous and thread-safe; the WebSocket consumer
runs them in worker threads so the event loop never blocks.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass

from django.conf import settings as dj_settings
from django.core.cache import cache

from apps.common.models import ApplicationSettings

from . import prompts
from .engines.assistant_builtin import RequiresLLM, run_builtin
from .engines.grammar import check_grammar
from .engines.issues import Issue, remove_overlaps
from .engines.proofread import diff_issues, parse_response, rewrite_issues
from .engines.ngram import BOS, combined_model
from .engines.spelling import check_spelling, is_known
from .engines.text_utils import SENTENCE_END, split_sentences, tokenize
from .models import AIRequestLog
from .providers.base import LLMConfig, LLMProvider, ProviderError, VisibleText, strip_thinking
from .providers.ollama import OllamaProvider
from .providers.openai_compatible import OpenAICompatibleProvider

logger = logging.getLogger("apps.ai")

ASSIST_OPERATIONS = {"correct_grammar", "improve", "rewrite", "professional", "simplify", "expand", "summarize",
                     "continue", "translate", "change_tone", "explain"}
MAX_ASSIST_CHARS = 60_000
MAX_BLOCK_CHARS = 20_000
LIVE_LLM_GRAMMAR = {"auto", "llm"}
PROOFREAD_RUN_CHARS = 1200
PROOFREAD_VERSION = "1"
# Lower temperatures keep corrections faithful; creative operations use the administrator's setting.
ASSIST_TEMPERATURE = {"correct_grammar": 0.0, "translate": 0.1, "summarize": 0.2, "professional": 0.2, "simplify": 0.2,
                      "change_tone": 0.3, "explain": 0.3}
LONG_OUTPUT_OPERATIONS = {"expand", "continue", "translate", "rewrite", "improve", "professional", "correct_grammar",
                          "change_tone", "simplify"}
# Operations that transform text paragraph by paragraph: long inputs are sent in chunks so the answer is never cut
# off by the output limit and the first paragraphs appear quickly.
CHUNKED_OPERATIONS = {"correct_grammar", "improve", "rewrite", "professional", "simplify", "translate", "change_tone"}
ASSIST_CHUNK_CHARS = 2500


def split_for_assist(text: str, limit: int = ASSIST_CHUNK_CHARS) -> tuple[list[str], str]:
    """Split long text at paragraph boundaries into chunks of at most ``limit`` characters (a single longer
    paragraph stays whole). Returns the chunks and the separator to join the results with."""
    if len(text) <= limit:
        return [text], ""
    sep = "\n\n" if re.search(r"\n\s*\n", text) else "\n"
    paragraphs = [p.strip() for p in (re.split(r"\n\s*\n", text) if sep == "\n\n" else text.split("\n"))]
    chunks: list[str] = []
    for para in filter(None, paragraphs):
        if chunks and len(chunks[-1]) + len(sep) + len(para) <= limit:
            chunks[-1] += sep + para
        else:
            chunks.append(para)
    return chunks or [text], sep


class AIError(Exception):
    def __init__(self, message: str, code: str = "ai_error"):
        super().__init__(message)
        self.code = code


def _hash(*parts) -> str:
    h = hashlib.sha1()
    for part in parts:
        h.update(str(part).encode("utf-8", "ignore"))
        h.update(b"\x00")
    return h.hexdigest()


def build_llm(app: ApplicationSettings, fast: bool = False) -> LLMProvider | None:
    """The configured local model. ``fast`` picks the smaller model for live checks and predictions, if set."""
    if app.ai_provider == ApplicationSettings.AIProvider.OLLAMA:
        base = app.ai_local_server_url or dj_settings.APP_DEFAULTS["AI_LOCAL_SERVER_URL"]
        cls = OllamaProvider
    elif app.ai_provider == ApplicationSettings.AIProvider.OPENAI_COMPATIBLE:
        base = app.ai_api_endpoint or app.ai_local_server_url
        cls = OpenAICompatibleProvider
    else:
        return None
    if not base:
        return None
    model = (app.ai_fast_model or app.ai_model) if fast else app.ai_model
    return cls(LLMConfig(provider=app.ai_provider, model=model, base_url=base, api_key=app.get_api_key(),
                         temperature=app.ai_temperature, max_tokens=app.ai_max_output_tokens,
                         timeout=float(app.ai_timeout_seconds), context_chars=app.ai_max_context_chars))


@dataclass
class UserContext:
    user_id: int | None
    personal_words: set[str]
    grammar: bool = True
    spelling: bool = True
    style: bool = True
    sentence_prediction: bool = True
    next_word: bool = True


def user_context(user) -> UserContext:
    prefs = getattr(user, "preferences", None) if user is not None else None
    if prefs is None:
        return UserContext(user_id=getattr(user, "id", None), personal_words=set())
    return UserContext(
        user_id=user.id,
        personal_words=set(prefs.personal_dictionary or []),
        grammar=prefs.grammar_check_enabled,
        spelling=prefs.spell_check_enabled,
        style=prefs.style_suggestions_enabled,
        sentence_prediction=prefs.sentence_prediction_enabled,
        next_word=prefs.next_word_prediction_enabled,
    )


def _document_vocabulary(context: str) -> set[str]:
    """Terms that appear repeatedly in the document are treated as known words (names, jargon)."""
    if not context:
        return set()
    counts: dict[str, int] = {}
    for word in re.findall(r"[A-Za-z][A-Za-z'-]{2,}", context):
        counts[word.lower()] = counts.get(word.lower(), 0) + 1
    return {w for w, c in counts.items() if c >= 3}


class AIService:
    def __init__(self, user=None, app_settings: ApplicationSettings | None = None):
        self.user = user
        self.app = app_settings or ApplicationSettings.load()
        self.uctx = user_context(user)
        self._llm = None
        self._fast_llm = None

    # ------------------------------------------------------------ helpers
    @property
    def llm(self) -> LLMProvider | None:
        if self._llm is None:
            self._llm = build_llm(self.app)
        return self._llm

    @property
    def fast_llm(self) -> LLMProvider | None:
        """Smaller model for latency-sensitive work (live proofreading, sentence completion)."""
        if not self.app.ai_fast_model:
            return self.llm
        if self._fast_llm is None:
            self._fast_llm = build_llm(self.app, fast=True)
        return self._fast_llm

    def _log(self, request_type, operation="", provider="", success=True, latency_ms=0, input_chars=0, output_chars=0,
             cached=False, error="", document_id=None, model=None):
        try:
            AIRequestLog.objects.create(
                user_id=self.uctx.user_id, request_type=request_type, operation=operation[:40], provider=provider[:40],
                model=(model or (self.app.ai_model if provider in {"ollama", "openai_compatible"} else ""))[:200],
                document_id=document_id, input_chars=input_chars, output_chars=output_chars, latency_ms=int(latency_ms),
                success=success, cached=cached, error_message=error[:500])
        except Exception:  # pragma: no cover
            logger.warning("Could not write AI request log", exc_info=True)

    def _model(self, context: str):
        return combined_model(self.uctx.user_id, context)

    # ------------------------------------------------------------ analyze
    def analyze_blocks(self, blocks: list[dict], context: str = "", document_id=None) -> list[dict]:
        """Analyse editor blocks. Each block: {id, text, kind, complete}. Cached per block text."""
        results = []
        for block in blocks[:200]:
            text = (block.get("text") or "")[:MAX_BLOCK_CHARS]
            issues = self.analyze_text(text, kind=block.get("kind") or "paragraph",
                                       block_complete=bool(block.get("complete", True)), context=context,
                                       document_id=document_id)
            results.append({"id": block.get("id"), "text_hash": _hash(text)[:12], "issues": issues})
        return results

    def analyze_text(self, text: str, kind: str = "paragraph", block_complete: bool = True, context: str = "",
                     document_id=None) -> list[dict]:
        app, u = self.app, self.uctx
        check_spell = app.spell_check_enabled and u.spelling
        check_gram = app.grammar_check_enabled and u.grammar
        check_style = app.style_suggestions_enabled and u.style
        if not text.strip() or not (check_spell or check_gram or check_style):
            return []
        vocab = _document_vocabulary(context)
        key = "ai:an:" + _hash(text, kind, block_complete, check_spell, check_gram, check_style, app.grammar_provider,
                               sorted(u.personal_words), u.user_id if app.grammar_provider == "llm" else "",
                               sorted(vocab & set(w.lower() for w in re.findall(r"[A-Za-z'-]+", text))))
        cached = cache.get(key)
        if cached is not None:
            return cached
        start = time.perf_counter()
        issues: list[Issue] = []
        model = self._model(context)
        if check_spell:
            issues += check_spelling(text, model, u.personal_words, vocab)
        categories = set()
        if check_gram:
            categories.add("grammar")
        if check_style:
            categories.add("style")
        if categories:
            issues += check_grammar(text, {"kind": kind, "block_complete": block_complete}, categories)
        provider_used = "builtin"
        if check_gram and app.grammar_provider == "languagetool" and app.languagetool_url:
            try:
                from .providers.languagetool import check_with_languagetool

                lt_issues = check_with_languagetool(app.languagetool_url, text)
                if not check_spell:
                    lt_issues = [i for i in lt_issues if i.type != "spelling"]
                if not check_style:
                    lt_issues = [i for i in lt_issues if i.type != "style"]
                issues = lt_issues + issues  # LanguageTool first => preferred on overlap
                provider_used = "languagetool"
            except ProviderError as exc:
                logger.info("LanguageTool unavailable, using built-in rules: %s", exc)
        merged = remove_overlaps(issues)
        # Fill in sentences for issues from external providers.
        spans = split_sentences(text)
        for issue in merged:
            if not issue.sentence:
                for span in spans:
                    if span.start <= issue.start < span.end + 1:
                        issue.sentence, issue.sentence_start = span.text, span.start
                        break
        result = [i.to_dict(text) for i in merged]
        elapsed = (time.perf_counter() - start) * 1000
        cache.set(key, result, dj_settings.AI_CACHE_SECONDS)
        if provider_used != "builtin":
            self._log(AIRequestLog.RequestType.ANALYZE, "grammar", provider_used, True, elapsed, len(text),
                      document_id=document_id)
        return result

    def _llm_grammar(self, text: str) -> list[Issue]:
        raw = self.llm.complete(prompts.SYSTEM_GRAMMAR, prompts.grammar_prompt(text), max_tokens=600, temperature=0,
                                timeout=min(self.app.ai_timeout_seconds, 30))
        match = re.search(r"\[.*\]", raw, flags=re.DOTALL)
        if not match:
            return []
        try:
            items = json.loads(match.group(0))
        except json.JSONDecodeError:
            return []
        issues = []
        used = set()
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            original = str(item.get("original") or "").strip()
            correction = str(item.get("correction") or "").strip()
            if not original or original == correction:
                continue
            pos = text.find(original)
            while pos != -1 and pos in used:
                pos = text.find(original, pos + 1)
            if pos == -1:
                continue
            used.add(pos)
            kind = item.get("type") if item.get("type") in {"grammar", "spelling", "style"} else "grammar"
            issues.append(Issue(start=pos, end=pos + len(original), type=kind, rule="LLM_PROOFREAD",
                                message="Suggested correction", explanation=str(item.get("explanation") or "")[:400],
                                replacements=[correction] if correction else [], source="llm"))
        return issues

    # ---------------------------------------------------------- proofread
    @property
    def live_proofread(self) -> bool:
        """True when live checking uses the local language model (the Grammarly-style second pass)."""
        app, u = self.app, self.uctx
        wanted = (app.grammar_check_enabled and u.grammar) or (app.spell_check_enabled and u.spelling)
        return bool(wanted and app.grammar_provider in LIVE_LLM_GRAMMAR and self.llm is not None)

    def proofread_blocks(self, blocks: list[dict], document_id=None) -> list[dict]:
        """LLM proofreading of whole blocks. Each block: {id, text}. Results are cached per sentence."""
        results = []
        for block in blocks[:10]:
            text = (block.get("text") or "")[:MAX_BLOCK_CHARS]
            issues, error = self.proofread_text(text, document_id=document_id)
            item = {"id": block.get("id"), "issues": issues}
            if error:
                item["error"] = error
            results.append(item)
        return results

    def proofread_text(self, text: str, document_id=None) -> tuple[list[dict], str]:
        if not self.live_proofread or len(re.findall(r"[A-Za-z]{2,}", text)) < 3:
            return [], ""
        app, u = self.app, self.uctx
        spans = split_sentences(text)
        per_sentence: dict[int, list[dict]] = {}
        keys = {}
        for idx, span in enumerate(spans):
            keys[idx] = "ai:pf:" + _hash(PROOFREAD_VERSION, app.ai_provider, self.fast_llm.config.model, span.text)
            cached = cache.get(keys[idx])
            if cached is not None:
                per_sentence[idx] = cached
        # Consecutive unchecked sentences are proofread together (fewer calls, better context).
        runs: list[list[int]] = []
        for idx, span in enumerate(spans):
            if idx in per_sentence:
                continue
            if runs and runs[-1][-1] == idx - 1 and span.end - spans[runs[-1][0]].start <= PROOFREAD_RUN_CHARS:
                runs[-1].append(idx)
            else:
                runs.append([idx])
        error = ""
        for run in runs:
            run_start, run_end = spans[run[0]].start, spans[run[-1]].end
            run_text = text[run_start:run_end]
            start = time.perf_counter()
            try:
                raw = self.fast_llm.complete(prompts.SYSTEM_PROOFREAD,
                                        prompts.proofread_prompt(run_text, text[max(0, run_start - 400):run_start]),
                                        max_tokens=min(2048, int(len(run_text) / 2.2) + 300), temperature=0,
                                        timeout=min(float(app.ai_timeout_seconds), 120.0), json_mode=True)
            except ProviderError as exc:
                self._log(AIRequestLog.RequestType.ANALYZE, "proofread", app.ai_provider, False,
                          (time.perf_counter() - start) * 1000, len(run_text), error=str(exc), document_id=document_id,
                          model=self.fast_llm.config.model)
                error = str(exc)
                break
            corrected, rewrites = parse_response(raw, run_text)
            self._log(AIRequestLog.RequestType.ANALYZE, "proofread", app.ai_provider, True,
                      (time.perf_counter() - start) * 1000, len(run_text), len(corrected), document_id=document_id,
                      model=self.fast_llm.config.model)
            found = diff_issues(run_text, corrected, is_known) + rewrite_issues(run_text, rewrites)
            for idx in run:
                s_start, s_end = spans[idx].start - run_start, spans[idx].end - run_start
                items = []
                for issue in found:
                    if issue.start >= s_start and issue.end <= s_end:
                        items.append({"start": issue.start - s_start, "end": issue.end - s_start, "type": issue.type,
                                      "rule": issue.rule, "message": issue.message, "title": issue.title,
                                      "explanation": issue.explanation, "replacements": issue.replacements})
                per_sentence[idx] = items
                cache.set(keys[idx], items, max(dj_settings.AI_CACHE_SECONDS, 24 * 3600))

        check_spell = app.spell_check_enabled and u.spelling
        check_gram = app.grammar_check_enabled and u.grammar
        check_style = app.style_suggestions_enabled and u.style
        personal = {w.lower() for w in u.personal_words}
        out: list[Issue] = []
        for idx, span in enumerate(spans):
            for item in per_sentence.get(idx, []):
                if (item["type"] == "spelling" and not check_spell) or (item["type"] == "grammar" and not check_gram) \
                        or (item["type"] == "style" and not check_style):
                    continue
                original = text[span.start + item["start"]:span.start + item["end"]]
                if item["type"] == "spelling" and original.lower() in personal:
                    continue
                out.append(Issue(start=span.start + item["start"], end=span.start + item["end"], type=item["type"],
                                 rule=item["rule"], message=item["message"], title=item["title"],
                                 explanation=item["explanation"], replacements=list(item["replacements"]), source="llm",
                                 sentence=span.text, sentence_start=span.start))
        return [i.to_dict(text) for i in sorted(out, key=lambda i: (i.start, i.end))], error

    # ------------------------------------------------------------ predict
    def predict(self, before: str, after: str = "", context: str = "", want_completion: bool = True,
                want_next_words: bool = True, document_id=None) -> dict:
        app, u = self.app, self.uctx
        want_next_words = want_next_words and app.next_word_prediction_enabled and u.next_word
        want_completion = want_completion and app.sentence_prediction_enabled and u.sentence_prediction
        result = {"next_words": [], "completion": "", "alternatives": [], "source": "none", "partial": ""}
        before = before[-app.ai_max_context_chars:]
        if not before.strip() or (after.strip() and not after.startswith((" ", "\n"))):
            return result
        context = context[-app.ai_max_context_chars:]
        key = "ai:pr:" + _hash(before[-400:], context[-1500:], want_completion, want_next_words, app.prediction_source,
                               app.ai_provider, app.ai_model, app.ai_fast_model, u.user_id)
        cached = cache.get(key)
        if cached is not None:
            return cached
        model = self._model(context + "\n" + before)
        tokens = tokenize(before)
        partial = ""
        ctx_tokens = tokens
        if before and not before[-1].isspace() and tokens and tokens[-1][-1:].isalnum():
            # The cursor touches a word: decide whether it is finished or still being typed.
            match = re.search(r"([A-Za-z\u00C0-\u024F'-]+)$", before)
            candidate = match.group(1) if match else ""
            if candidate:
                prev = [t.lower() for t in tokens[:-1]]
                pctx = tuple(([BOS] if len(prev) < 3 else []) + prev[-3:])
                as_word = model.score(candidate.lower(), pctx)
                completions = model.next_words(pctx, limit=5, prefix=candidate)
                completion_mass = sum(c["score"] for c in completions)
                if completion_mass > as_word * 1.5 or as_word == 0:
                    partial = candidate
                    ctx_tokens = tokens[:-1]
        result["partial"] = partial
        sentence_tokens = []
        for tok in reversed(ctx_tokens):
            if tok in SENTENCE_END:
                break
            sentence_tokens.insert(0, tok.lower())
        at_sentence_start = not sentence_tokens
        lowered_ctx = tuple(([BOS] if len(sentence_tokens) < 3 else []) + sentence_tokens[-3:])

        if want_next_words:
            exclude = set() if partial else {"."}
            words = model.next_words(lowered_ctx, limit=5, prefix=partial, min_context=1, exclude=exclude)
            if partial and len(partial) < 2:
                words = []
            lead = "" if (partial or before[-1:].isspace()) else " "
            for w in words:
                if partial:
                    w["insert"] = w["word"][len(partial):] if w["word"].lower().startswith(partial.lower()) else w["word"]
                else:
                    w["insert"] = (w["word"] if w["word"] in {".", ",", ";", ":", "!", "?"} else lead + w["word"])
            result["next_words"] = words
        if want_completion and (not at_sentence_start or partial):
            completion, alternatives, source = self._completion(before, context, model, lowered_ctx, partial)
            result.update(completion=completion, alternatives=alternatives, source=source)
        elif result["next_words"]:
            result["source"] = "ngram"
        cache.set(key, result, 120)
        return result

    def _completion(self, before, context, model, lowered_ctx, partial):
        app = self.app
        use_llm = self.llm is not None and app.prediction_source in {"auto", "llm"}
        if use_llm:
            start = time.perf_counter()
            try:
                timeout = min(float(app.ai_timeout_seconds), 12.0)
                raw = self.fast_llm.complete(prompts.SYSTEM_COMPLETION,
                                        prompts.completion_prompt(before[-1500:], context[-2500:], alternatives=3),
                                        max_tokens=80, temperature=min(app.ai_temperature + 0.2, 1.0), timeout=timeout,
                                        stop=["\n\n"])
                options = self._clean_completions(raw, before)
                self._log(AIRequestLog.RequestType.PREDICT, "completion", app.ai_provider, True,
                          (time.perf_counter() - start) * 1000, len(before), len(options[0]) if options else 0)
                if options:
                    return options[0], options[1:3], "llm"
            except ProviderError as exc:
                self._log(AIRequestLog.RequestType.PREDICT, "completion", app.ai_provider, False,
                          (time.perf_counter() - start) * 1000, len(before), error=str(exc))
                if app.prediction_source == "llm":
                    return "", [], "error"
        # Statistical model
        alternatives = []
        first_words = [None]
        if partial:
            cands = model.next_words(lowered_ctx, limit=3, prefix=partial)
            first_words = [c["word"] for c in cands] or []
        else:
            cands = model.next_words(lowered_ctx, limit=3, min_context=2)
            first_words = [c["word"] for c in cands if c["word"] not in {".", ",", ";", ":"}][:3]
        for word in first_words:
            text, confidence = model.continue_sentence(lowered_ctx, first_word=word, min_context=2,
                                                       min_prob=0.0 if partial else 0.02)
            if not text or confidence < 0.04:
                continue
            if partial:
                if not text.lower().startswith(partial.lower()):
                    continue
                text = text[len(partial):]
            else:
                text = ("" if before.endswith((" ", "\n")) else " ") + text
            if text.strip() and text not in alternatives:
                alternatives.append(text)
        if not alternatives:
            return "", [], "ngram"
        return alternatives[0], alternatives[1:], "ngram"

    @staticmethod
    def _clean_completions(raw: str, before: str) -> list[str]:
        options = []
        tail = before.rstrip()[-60:].lower()
        for line in raw.splitlines():
            line = re.sub(r"^\s*(?:\d+[.)]|[-*•])\s*", "", line).strip().strip('"“”').strip()
            if not line or line.lower().startswith(("here", "sure", "continuation")):
                continue
            # Remove any echo of the text before the cursor.
            low = line.lower()
            for size in range(min(len(tail), len(low)), 8, -1):
                if tail.endswith(low[:size]):
                    line = line[size:].lstrip()
                    break
            # Keep only the current sentence.
            m = re.search(r"[.!?](\s|$)", line)
            if m:
                line = line[:m.start() + 1]
            words = line.split()
            if not words:
                continue
            line = " ".join(words[:24])
            needs_space = bool(before) and not before[-1].isspace() and line[0].isalnum()
            options.append((" " if needs_space else "") + line)
            if len(options) >= 3:
                break
        return options

    # ------------------------------------------------------------- assist
    def assist(self, operation: str, text: str, options: dict | None = None, context: str = "", document_id=None,
               on_delta=None, cancelled=None) -> dict:
        """Run an assistant operation. ``on_delta(text_so_far)`` receives the answer while the model writes it;
        setting the ``cancelled`` event stops a streaming answer."""
        if not self.app.ai_assistant_enabled:
            raise AIError("The AI assistant has been disabled by the administrator.", "disabled")
        if operation not in ASSIST_OPERATIONS:
            raise AIError("Unknown assistant operation.", "invalid")
        options = options or {}
        text = (text or "").strip()
        if not text:
            raise AIError("Select some text (or the whole document) first.", "empty")
        if len(text) > MAX_ASSIST_CHARS:
            raise AIError(f"The selection is too long ({len(text):,} characters). The limit is {MAX_ASSIST_CHARS:,}.", "too_long")
        if operation == "translate":
            language = str(options.get("language") or "").strip()
            if language not in self.app.languages:
                raise AIError("Choose one of the supported languages.", "invalid")
        if operation == "change_tone" and options.get("tone") not in {"formal", "informal", "technical", "conversational",
                                                                      "friendly", "persuasive", "confident"}:
            options["tone"] = "formal"
        context = context[-self.app.ai_max_context_chars:]
        key = "ai:as:" + _hash(operation, text, json.dumps(options, sort_keys=True), context[-2000:], self.app.ai_provider,
                               self.app.ai_model, self.app.ai_temperature, self.app.translation_provider)
        cached = cache.get(key)
        if cached is not None and operation not in {"rewrite", "continue"}:
            self._log(AIRequestLog.RequestType.ASSIST, operation, cached["provider"], True, 0, len(text),
                      len(cached["result"]), cached=True, document_id=document_id)
            return {**cached, "cached": True}
        start = time.perf_counter()
        provider_name = "builtin"
        try:
            if operation == "translate" and self.app.translation_provider == "libretranslate" and self.app.libretranslate_url:
                from .providers.libretranslate import translate_with_libretranslate

                provider_name = "libretranslate"
                result = translate_with_libretranslate(self.app.libretranslate_url, text, options["language"],
                                                       timeout=self.app.ai_timeout_seconds)
            elif self.llm is not None:
                provider_name = self.app.ai_provider
                result = self._llm_assist(operation, text, context, options, on_delta, cancelled)
            else:
                model = self._model(context)
                result = run_builtin(operation, text, model, options)
        except RequiresLLM as exc:
            self._log(AIRequestLog.RequestType.ASSIST, operation, provider_name, False, (time.perf_counter() - start) * 1000,
                      len(text), error=str(exc), document_id=document_id)
            raise AIError(str(exc), "requires_llm")
        except ProviderError as exc:
            self._log(AIRequestLog.RequestType.ASSIST, operation, provider_name, False, (time.perf_counter() - start) * 1000,
                      len(text), error=str(exc), document_id=document_id)
            # Fall back to the offline engines where possible.
            try:
                model = self._model(context)
                result = run_builtin(operation, text, model, options)
                payload = {"result": result, "provider": "builtin", "operation": operation,
                           "notice": f"The local AI server failed ({exc}); an offline fallback was used."}
                return payload
            except RequiresLLM:
                raise AIError(f"The local AI server is unavailable: {exc}", "provider_unavailable")
        elapsed = (time.perf_counter() - start) * 1000
        payload = {"result": result, "provider": provider_name, "operation": operation, "elapsed_ms": int(elapsed)}
        cache.set(key, payload, dj_settings.AI_CACHE_SECONDS)
        self._log(AIRequestLog.RequestType.ASSIST, operation, provider_name, True, elapsed, len(text), len(result),
                  document_id=document_id)
        return payload

    def _llm_assist(self, operation: str, text: str, context: str, options: dict, on_delta=None, cancelled=None) -> str:
        app = self.app
        chunks, sep = split_for_assist(text) if operation in CHUNKED_OPERATIONS else ([text], "")
        temperature = min(app.ai_temperature, ASSIST_TEMPERATURE.get(operation, app.ai_temperature))
        outputs: list[str] = []
        for chunk in chunks:
            max_tokens = app.ai_max_output_tokens
            if operation in LONG_OUTPUT_OPERATIONS:
                max_tokens = max(max_tokens, min(4096, int(len(chunk) / 3) + 200))
            prompt = prompts.assistant_prompt(operation, chunk, context, options)
            if on_delta is None:
                out = self.llm.complete(prompts.SYSTEM_ASSISTANT, prompt, max_tokens=max_tokens, temperature=temperature)
            else:
                done = sep.join(outputs) + (sep if outputs else "")
                visible = VisibleText()
                last = 0.0
                for piece in self.llm.stream(prompts.SYSTEM_ASSISTANT, prompt, max_tokens=max_tokens, temperature=temperature):
                    if cancelled is not None and cancelled.is_set():
                        raise AIError("Cancelled.", "cancelled")
                    current = visible.add(piece)
                    now = time.monotonic()
                    if current and now - last >= 0.1:
                        on_delta(done + current)
                        last = now
                out = strip_thinking(visible.raw)
            out = self._clean_assist_output(out)
            if not out:
                raise ProviderError("The model returned an empty response.")
            outputs.append(out)
            if on_delta is not None:
                on_delta(sep.join(outputs))
        return sep.join(outputs)

    @staticmethod
    def _clean_assist_output(text: str) -> str:
        text = text.strip()
        text = re.sub(r"^(?:here(?: is|'s)[^:\n]*:|sure[^:\n]*:)\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"^<<<\s*|\s*>>>$", "", text)
        if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'“”":
            text = text[1:-1]
        return text.strip()

    # ------------------------------------------------------------- status
    def status(self) -> dict:
        app = self.app
        info = {
            "provider": app.ai_provider,
            "model": app.ai_model,
            "fast_model": app.ai_fast_model or app.ai_model,
            "llm_configured": self.llm is not None,
            "grammar_provider": app.grammar_provider,
            "translation_provider": app.translation_provider,
            "prediction_source": app.prediction_source,
            "llm_operations_available": self.llm is not None,
            "live_proofread": self.live_proofread,
        }
        return info

    def test_connection(self) -> dict:
        start = time.perf_counter()
        results = {}
        if self.llm is not None:
            try:
                health = self.llm.health()
                sample = self.llm.complete("Reply with the single word OK.", "Say OK.", max_tokens=5, temperature=0,
                                           timeout=min(self.app.ai_timeout_seconds, 60))
                results["llm"] = {"ok": True, **health, "sample": sample.strip()[:50]}
            except ProviderError as exc:
                results["llm"] = {"ok": False, "error": str(exc)}
            except ValueError as exc:
                results["llm"] = {"ok": False, "error": str(exc)}
        else:
            results["llm"] = {"ok": True, "detail": "Built-in offline engines are active (no LLM configured)."}
        if self.app.grammar_provider == "languagetool":
            from .providers.languagetool import languagetool_health

            try:
                results["languagetool"] = languagetool_health(self.app.languagetool_url)
            except (ProviderError, ValueError) as exc:
                results["languagetool"] = {"ok": False, "error": str(exc)}
        if self.app.translation_provider == "libretranslate":
            from .providers.libretranslate import translate_with_libretranslate

            try:
                translate_with_libretranslate(self.app.libretranslate_url, "Hello", "French", timeout=20)
                results["libretranslate"] = {"ok": True}
            except (ProviderError, ValueError) as exc:
                results["libretranslate"] = {"ok": False, "error": str(exc)}
        elapsed = (time.perf_counter() - start) * 1000
        ok = all(r.get("ok") for r in results.values())
        self._log(AIRequestLog.RequestType.TEST, "test", self.app.ai_provider, ok, elapsed)
        return {"ok": ok, "results": results, "elapsed_ms": int(elapsed)}
