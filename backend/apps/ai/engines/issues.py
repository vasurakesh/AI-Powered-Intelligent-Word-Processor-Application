from __future__ import annotations

from dataclasses import dataclass, field

# spelling => red underline, grammar => blue underline, style => green underline
ISSUE_TYPES = ("spelling", "grammar", "style")


@dataclass
class Issue:
    start: int
    end: int
    type: str
    rule: str
    message: str
    explanation: str = ""
    replacements: list[str] = field(default_factory=list)
    source: str = "builtin"
    sentence: str = ""
    sentence_start: int = 0
    title: str = ""

    def to_dict(self, text: str) -> dict:
        corrected_sentence = ""
        if self.sentence and self.replacements:
            rel_start = self.start - self.sentence_start
            rel_end = self.end - self.sentence_start
            corrected_sentence = self.sentence[:rel_start] + self.replacements[0] + self.sentence[rel_end:]
        return {
            "id": f"{self.rule}:{self.start}:{self.end}",
            "start": self.start,
            "end": self.end,
            "type": self.type,
            "rule": self.rule,
            "original": text[self.start:self.end],
            "message": self.message,
            "title": self.title or ("Correct the spelling" if self.type == "spelling" else self.message),
            "explanation": self.explanation,
            "replacements": self.replacements[:5],
            "sentence": self.sentence,
            "corrected_sentence": corrected_sentence,
            "source": self.source,
        }


def remove_overlaps(issues: list[Issue]) -> list[Issue]:
    """Keep the most important non-overlapping issues (spelling > grammar > style, then longer spans)."""
    priority = {"spelling": 0, "grammar": 1, "style": 2}
    ordered = sorted(issues, key=lambda i: (priority.get(i.type, 3), i.start, -(i.end - i.start)))
    kept: list[Issue] = []
    for issue in ordered:
        if issue.end <= issue.start:
            continue
        if any(not (issue.end <= k.start or issue.start >= k.end) for k in kept):
            continue
        kept.append(issue)
    return sorted(kept, key=lambda i: i.start)
