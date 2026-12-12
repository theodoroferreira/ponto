"""What the model knows about the current interview: transcript, screenshot, answers."""

from __future__ import annotations

from typing import Literal

from .transcribe import Utterance

_LABELS = {"interviewer": "Interviewer", "you": "You"}


class SessionContext:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._summary: str | None = None
        self._items: list[str] = []
        self.screenshot: bytes | None = None

    def add_utterance(self, u: Utterance) -> None:
        self._items.append(f"{_LABELS[u.speaker]}: {u.text}")

    def remove_utterance(self, u: Utterance) -> bool:
        line = f"{_LABELS[u.speaker]}: {u.text}"
        for i in range(len(self._items) - 1, -1, -1):
            if self._items[i] == line:
                del self._items[i]
                return True
        return False

    def set_screenshot(self, png: bytes) -> None:
        self.screenshot = png

    def add_answer(self, kind: Literal["ask", "auto"], text: str) -> None:
        self._items.append(f"Assistant: {text}")

    def render(self) -> str:
        lines = []
        if self._summary:
            lines += ["Summary of earlier conversation:", self._summary]
        return "\n".join(lines + self._items)

    def estimated_tokens(self) -> int:
        return len(self.render()) // 4

    def needs_compaction(self, limit: int) -> bool:
        return self.estimated_tokens() > limit

    def old_text(self, keep_last: int = 20) -> str:
        old = self._items[:-keep_last] if len(self._items) > keep_last else []
        if not old:
            return ""
        head = [self._summary] if self._summary else []
        return "\n".join(head + old)

    def compact(self, summary: str, keep_last: int = 20) -> None:
        if len(self._items) <= keep_last:
            return
        self._summary = summary
        self._items = self._items[-keep_last:]
