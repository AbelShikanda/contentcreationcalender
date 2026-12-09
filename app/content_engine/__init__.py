"""Content generation engine package.

Rule-based, deterministic content generation for the content calendar.
No paid LLM or AI service dependencies. Modular so a local LLM provider
can be swapped in later.
"""

from .generation_service import generate_content, get_generation_history, restore_generation

__all__ = ["generate_content", "get_generation_history", "restore_generation"]
