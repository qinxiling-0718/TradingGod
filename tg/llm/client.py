"""LLM client interface. Default is a no-op so the kernel stays offline."""

from __future__ import annotations

from typing import Protocol


class LLMClient(Protocol):
    def complete(self, prompt: str, *, system: str | None = None) -> str:
        ...


class NullClient:
    """Offline default used by the v1 agent runtime."""

    def complete(self, prompt: str, *, system: str | None = None) -> str:
        return ""
