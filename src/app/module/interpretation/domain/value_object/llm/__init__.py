"""LLM value objects: a prompt sent to the model and the completion it returns."""

from __future__ import annotations

from .completion import Completion
from .prompt import Prompt


__all__ = ("Completion", "Prompt")
