from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Intent:
    llm_text: str


class IntentRouter:
    """No-op intent router for a pure voice assistant (no photo/vision logic)."""

    @classmethod
    def from_config(cls, config: dict) -> "IntentRouter":
        return cls()

    def analyze(self, text: str) -> Intent:
        return Intent(llm_text=text.strip())
