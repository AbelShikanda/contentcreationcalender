"""Content generation engine package.

Rule-based, deterministic content generation for the content calendar.
No paid LLM or AI service dependencies. Modular so a local LLM provider
can be swapped in later.
"""

from .generation_service import generate_content, get_generation_history, restore_generation
from .idea_package import generate_package, insert_package, generate_piece

__all__ = [
    "generate_content",
    "get_generation_history",
    "restore_generation",
    "generate_package",
    "insert_package",
    "generate_piece",
]
