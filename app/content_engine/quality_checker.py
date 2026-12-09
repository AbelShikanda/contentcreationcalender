"""Quality checks for generated content."""


def check_content(platform, content, brand_profile, previous_content, excluded_keywords, task_date):
    warnings = []
    text = content or ""

    # Required platform fields present (basic)
    if not text.strip():
        warnings.append("No content generated.")

    # Repeated phrases
    words = text.split()
    if len(words) > 10:
        from collections import Counter
        common = [w for w, c in Counter(words).most_common(5) if c > 2 and len(w) > 3]
        if common:
            warnings.append(f"Repeated phrases detected: {', '.join(common[:3])}")

    # Excluded keywords
    excl = [k.strip().lower() for k in (excluded_keywords or []) if k.strip()]
    text_l = text.lower()
    found_excl = [k for k in excl if k in text_l]
    if found_excl:
        warnings.append(f"Excluded keywords present: {', '.join(found_excl)}")

    # Unverified claims markers
    if any(phrase in text_l for phrase in ("guaranteed", "100%", "proven", "best in the world")):
        warnings.append("Potential unverified claim — review before publishing.")

    # Repetition vs previous content
    if previous_content:
        prev_text = " ".join(p.get("content", "") for p in previous_content)
        overlap = sum(1 for w in set(text_l.split()) if w in prev_text.lower() and len(w) > 4)
        if overlap > 8:
            warnings.append("Content is similar to recent posts — consider a fresh angle.")

    # Length sanity by platform
    length = len(text)
    if platform == "Threads" and length > 280:
        warnings.append("Threads content may be too long.")
    if platform in ("Twitter", "X") and length > 280:
        warnings.append("Content exceeds typical tweet length.")

    return warnings
