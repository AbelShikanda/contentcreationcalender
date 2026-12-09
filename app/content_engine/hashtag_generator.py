"""Deterministic hashtag generation."""


def generate_hashtags(text, keywords, max_tags=8):
    tags = set()
    for k in (keywords or []):
        k = k.strip()
        if not k:
            continue
        tag = "#" + "".join(ch for ch in k if ch.isalnum())
        if tag and len(tag) > 1:
            tags.add(tag)
    # Extract capitalized words / acronyms from text as hashtags
    import re
    for word in re.findall(r"\b[A-Z][A-Za-z]+\b", text or ""):
        if len(word) >= 3:
            tags.add("#" + word)
    ordered = sorted(tags)
    return ordered[:max_tags]
