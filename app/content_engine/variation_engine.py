"""Deterministic variation engine: opening styles, angles, CTA structures."""


OPENINGS = [
    "Here's why {topic} matters right now.",
    "Let's talk about {topic}.",
    "If you're following {topic}, here's what you need to know.",
    "{topic} is changing the game — here's the takeaway.",
    "A quick thought on {topic}.",
]

ANGLES = [
    "the practical angle",
    "the strategic angle",
    "the customer angle",
    "the industry angle",
    "the future angle",
]

CTAS = [
    "What's your take? Let us know in the comments.",
    "Read the full story — link in bio.",
    "Connect with us to learn more.",
    "Share this with your network.",
    "Visit our website for details.",
]


def pick(seed_value, options):
    """Deterministically pick an option from a list based on a seed value."""
    if not options:
        return ""
    import hashlib
    h = int(hashlib.sha256(str(seed_value).encode("utf-8")).hexdigest(), 16)
    return options[h % len(options)]


def opening_style(seed, topic):
    return pick(seed + ":opening", OPENINGS).replace("{topic}", topic)


def content_angle(seed):
    return pick(seed + ":angle", ANGLES)


def call_to_action(seed):
    return pick(seed + ":cta", CTAS)
