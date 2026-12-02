from typing import Protocol

from .models import Collection


class SourceAdapter(Protocol):
    """Contract implemented by each REA source-specific adapter."""

    source_name: str

    def collect(self, *, max_steps: int | None = None,
                max_problems: int | None = None) -> Collection:
        ...
