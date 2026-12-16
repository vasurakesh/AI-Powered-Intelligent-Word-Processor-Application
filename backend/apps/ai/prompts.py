"""Prompt templates for local LLMs. Kept in one place so they can be tuned."""

BASE_RULES = (
    "Return only the resulting text. Do not add explanations, headings, quotes or notes. "
    "Preserve the meaning, facts, names and numbers. Keep the same language as the input unless asked to translate."
)

OPERATIONS = {
    "correct_grammar": "Correct all grammar, spelling and punctuation mistakes in the text. Change nothing else.",
    "improve": "Improve the clarity, flow and word choice of the text while keeping its meaning and length similar.",
    "rewrite": "Rewrite the text using different wording and sentence structure while keeping the same meaning.",
    "professional": "Rewrite the text in a professional, formal business tone suitable for official correspondence.",
    "simplify": "Rewrite the text in plain, simple language with short sentences that anyone can understand.",
    "expand": "Expand the text into a more detailed version, adding relevant supporting detail and explanation "
              "consistent with the context. About two to three times the original length.",
    "summarize": "Write a concise summary of the text capturing the key points.",
    "continue": "Continue writing from where the text ends. Write one or two paragraphs that follow naturally, "
                "matching the tone, terminology and style. Output only the new text.",
    "translate": "Translate the text into {language}. Output only the translation.",
    "change_tone": "Rewrite the text in a {tone} tone while keeping its meaning.",
    "explain": "Explain the meaning of the text in simple terms for a general reader in a short paragraph.",
}

SYSTEM_ASSISTANT = (
    "You are a writing assistant embedded in an offline word processor used in professional settings. "
    + BASE_RULES
)

SYSTEM_COMPLETION = (
    "You are the autocomplete engine of a word processor. You predict how the user's current sentence continues. "
    "Reply with the continuation only: no quotes, no repetition of the given text, at most 20 words, "
    "ending at the end of the sentence. Match the document's tone and terminology."
)

SYSTEM_GRAMMAR = (
    "You are a meticulous English proofreader. Find grammar, spelling, punctuation and word-usage errors. "
    "Respond ONLY with a JSON array. Each item: {\"original\": exact erroneous words copied from the text, "
    "\"correction\": replacement words, \"type\": \"grammar\"|\"spelling\"|\"style\", \"explanation\": short reason}. "
    "Return [] when there are no errors. Do not flag correct text."
)


def assistant_prompt(operation: str, text: str, context: str = "", options: dict | None = None) -> str:
    options = options or {}
    instruction = OPERATIONS[operation].format(language=options.get("language", "English"),
                                               tone=options.get("tone", "formal"))
    parts = [f"Task: {instruction}"]
    if context and operation in {"continue", "expand", "rewrite", "improve", "professional", "change_tone"}:
        parts.append(f"Surrounding document (for terminology, tone and consistency only):\n<<<\n{context}\n>>>")
    parts.append(f"Text:\n<<<\n{text}\n>>>")
    return "\n\n".join(parts)


def completion_prompt(before: str, context: str = "", alternatives: int = 1) -> str:
    parts = []
    if context:
        parts.append(f"Earlier in the document:\n<<<\n{context}\n>>>")
    parts.append(f"Text before the cursor:\n<<<\n{before}\n>>>")
    if alternatives > 1:
        parts.append(f"Give {alternatives} different likely continuations, one per line, without numbering.")
    else:
        parts.append("Continue the current sentence.")
    return "\n\n".join(parts)


def grammar_prompt(text: str) -> str:
    return f"Text to proofread:\n<<<\n{text}\n>>>"
