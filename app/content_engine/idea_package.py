"""Turn stored content ideas into brand- and knowledge-grounded content packages.

This module is intentionally deterministic and local: it composes platform-specific
copy from the organization's stored idea, brand profile, pillars, context and
knowledge-base documents. It never invents statistics or client stories.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import date, datetime, timedelta

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
AUTO_RESCHEDULE_EXTENSION_DAYS = 60

OPENINGS = [
    "One story worth pausing on: {topic}.",
    "Here's the part of {topic} most people skim past.",
    "A quick thought on {topic}, and why it matters beyond the headline.",
    "If you run a growing business, {topic} is worth a second look.",
    "The headline is about {topic}. The useful lesson is about operations.",
    "Most conversations about {topic} stop at the buzzword. Let's go one level deeper.",
]

CTAS = [
    "If this is the kind of operational problem you're working through, let's compare notes.",
    "What would this look like inside your business? That's the conversation worth having.",
    "If you're mapping this out for your team, we're happy to compare approaches.",
    "Save this if it's relevant, and share it with someone building the same thing.",
    "Follow along if you want more practical notes on engineering better operations.",
]


def _clean(value, limit=None):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if limit and len(text) > limit:
        return text[:limit].rstrip() + "…"
    return text


def _body(value, limit=None):
    """Normalize whitespace while preserving paragraph and line breaks."""
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    if limit and len(text) > limit:
        return text[:limit].rstrip() + "…"
    return text


def _split_list(value):
    text = str(value or "")
    text = re.sub(r"(?m)^\s*\d+[\.\)]\s*", "", text)
    parts = re.split(r"[\n,;]+", text)
    out = []
    for part in parts:
        item = _clean(part).strip(" .-")
        if item and item.lower() not in [x.lower() for x in out]:
            out.append(item)
    return out


def _topic(idea):
    title = _clean(idea.get("title"))
    title = re.sub(r"^(idea|concept|draft)\s*[:\-–]\s*", "", title, flags=re.I)
    return title or "this development"


def _summary(idea):
    description = _clean(idea.get("description"))
    concept = _clean(idea.get("concept"))
    parts = []
    for part in (description, concept):
        if part and part.lower() not in " ".join(parts).lower():
            parts.append(part)
    if parts:
        return " ".join(parts)
    notes = _clean(idea.get("notes"))
    notes = re.sub(r"Derived from global development:.*", "", notes, flags=re.I)
    return notes or _topic(idea)


def _angle(idea):
    angle = _clean(idea.get("content_angle"))
    low = angle.lower().strip(" .")
    if low in ("pov", "p.o.v", "point of view", "point-of-view"):
        return "a point-of-view angle"
    if low in ("how to", "how-to", "tutorial"):
        return "a practical how-to angle"
    if len(angle) < 4:
        return "a practical operational angle"
    return angle or "a practical operational angle"


def _idea_text(idea):
    return " ".join(str(idea.get(k) or "") for k in (
        "title", "description", "concept", "content_angle", "objective", "notes",
        "tags", "pillar", "format", "campaign",
    )).lower()


def _keywords(idea):
    text = _idea_text(idea)
    words = re.findall(r"[a-z][a-z0-9\-]{2,}", text)
    stop = {
        "the", "and", "for", "with", "this", "that", "from", "into", "about",
        "your", "our", "their", "they", "will", "what", "when", "where", "how",
        "why", "more", "than", "have", "has", "are", "was", "were", "not",
        "can", "could", "should", "would", "but", "its", "it's", "you", "we",
        "a", "an", "of", "to", "in", "on", "by", "as", "at", "or", "is", "be",
    }
    out = []
    for word in words:
        if word in stop or word in out:
            continue
        out.append(word)
    return out


def _technical(idea):
    text = _idea_text(idea)
    terms = (
        "code", "api", "developer", "github", "software", "engineering",
        "automation", "database", "python", "javascript", "cloud", "integration",
        "system architecture", "technical", "data pipeline", "ai model", "llm",
    )
    return any(term in text for term in terms)


def _launch(idea):
    text = _idea_text(idea)
    return any(term in text for term in (
        "launch", "release", "new product", "rollout", "announce", "go-to-market",
    ))


def _longform(idea):
    text = _idea_text(idea)
    return any(term in text for term in (
        "article", "research", "analysis", "deep dive", "long-form", "longform",
        "report", "whitepaper", "case study",
    ))


def load_brand(db, org_id):
    profile_row = db.execute(
        "SELECT * FROM company_profiles WHERE org_id = ?", (org_id,)
    ).fetchone()
    profile = dict(profile_row) if profile_row else {}
    org = db.execute("SELECT name FROM organizations WHERE id = ?", (org_id,)).fetchone()
    pillars = [
        dict(r) for r in db.execute(
            "SELECT name, description FROM company_content_pillars "
            "WHERE org_id = ? AND active = 1 ORDER BY sort_order, name",
            (org_id,),
        ).fetchall()
    ]
    approved_hooks = []
    approved_ctas = []
    approved_hashtags = []
    try:
        approved_rows = db.execute(
            "SELECT content FROM content_knowledge WHERE org_id = ? "
            "ORDER BY created_at DESC LIMIT 15",
            (org_id,),
        ).fetchall()
    except Exception:
        approved_rows = []
    for row in approved_rows:
        content = row["content"] or ""
        lines = [line.strip(" \t-*\u2022#") for line in content.splitlines() if line.strip()]
        if lines:
            hook = lines[0].strip("\"' ")
            if 12 <= len(hook) <= 180 and hook not in approved_hooks:
                approved_hooks.append(hook)
            cta = lines[-1].strip()
            if 8 <= len(cta) <= 200 and cta not in approved_ctas:
                approved_ctas.append(cta)
        for tag in re.findall(r"#[A-Za-z0-9_]{2,}", content):
            if tag not in approved_hashtags:
                approved_hashtags.append(tag)
    return {
        "company": profile.get("company_name") or (org.get("name") if org else "the company"),
        "description": profile.get("company_description") or "",
        "voice": profile.get("brand_voice") or profile.get("communication_style") or "",
        "style": profile.get("communication_style") or "",
        "audience": profile.get("target_audience") or "",
        "demographics": profile.get("customer_demographics") or "",
        "positioning": profile.get("brand_positioning") or "",
        "terminology": profile.get("preferred_terminology") or "",
        "guidelines": profile.get("brand_guidelines") or "",
        "services": profile.get("services") or "",
        "products": profile.get("products") or "",
        "usps": profile.get("unique_selling_points") or "",
        "keywords": profile.get("industry_keywords") or "",
        "avoid": profile.get("keywords_to_avoid") or "",
        "pillars": pillars,
        "approved_hooks": approved_hooks,
        "approved_ctas": approved_ctas,
        "approved_hashtags": approved_hashtags,
    }


def retrieve_knowledge(db, org_id, idea, limit=4):
    """Find knowledge-base and company-context material relevant to an idea."""
    keywords = set(_keywords(idea))
    if not keywords:
        return {"documents": [], "context": [], "activities": [], "snippets": [], "sources": []}

    documents = []
    try:
        rows = db.execute(
            "SELECT id, title, description, category, tags, extracted_text "
            "FROM company_documents WHERE org_id = ? AND extraction_status = 'done'",
            (org_id,),
        ).fetchall()
    except Exception:
        rows = []
    for row in rows:
        haystack = " ".join(str(row[k] or "") for k in ("title", "description", "category", "tags", "extracted_text")).lower()
        score = sum(1 for kw in keywords if kw in haystack)
        if score:
            text = _clean(row["extracted_text"] or row["description"] or row["title"] or "", 320)
            documents.append({
                "id": row["id"],
                "title": row["title"] or "Knowledge document",
                "category": row["category"] or "",
                "kind": "document",
                "score": score,
                "snippet": text,
            })
    try:
        approved_rows = db.execute(
            "SELECT id, title, platform, tags, content FROM content_knowledge WHERE org_id = ?",
            (org_id,),
        ).fetchall()
    except Exception:
        approved_rows = []
    for row in approved_rows:
        haystack = " ".join(str(row[k] or "") for k in ("title", "platform", "tags", "content")).lower()
        score = sum(1 for kw in keywords if kw in haystack)
        if score:
            documents.append({
                "id": row["id"],
                "title": row["title"] or "Approved content",
                "category": "Approved Content",
                "kind": "approved",
                "score": score + 0.5,
                "snippet": _clean(row["content"], 320),
            })
    documents.sort(key=lambda d: (-d["score"], d["title"]))

    context = []
    try:
        rows = db.execute(
            "SELECT id, title, description, category, priority FROM company_context "
            "WHERE org_id = ? AND status = 'active'",
            (org_id,),
        ).fetchall()
    except Exception:
        rows = []
    for row in rows:
        haystack = " ".join(str(row[k] or "") for k in ("title", "description", "category")).lower()
        score = sum(1 for kw in keywords if kw in haystack)
        if score:
            context.append({
                "id": row["id"],
                "title": row["title"],
                "description": _clean(row["description"], 240),
                "category": row["category"] or "",
                "score": score,
            })
    context.sort(key=lambda d: (-d["score"], d["title"]))

    activities = []
    try:
        rows = db.execute(
            "SELECT id, title, description, activity_type, start_date, end_date "
            "FROM company_activities WHERE org_id = ? AND status IN ('upcoming','active')",
            (org_id,),
        ).fetchall()
    except Exception:
        rows = []
    for row in rows:
        haystack = " ".join(str(row[k] or "") for k in ("title", "description", "activity_type")).lower()
        score = sum(1 for kw in keywords if kw in haystack)
        if score:
            activities.append({
                "id": row["id"],
                "title": row["title"],
                "description": _clean(row["description"], 240),
                "score": score,
            })
    activities.sort(key=lambda d: (-d["score"], d["title"]))

    snippets = []
    sources = []
    for doc in documents[:limit]:
        snippets.append(doc["snippet"])
        sources.append({
            "kind": doc.get("kind", "document"),
            "id": doc["id"],
            "title": doc["title"],
        })

    return {
        "documents": documents[:limit],
        "context": context[:limit],
        "activities": activities[:limit],
        "snippets": [item for item in snippets if item],
        "sources": sources,
    }


def platform_suitability(platform, idea):
    name = (platform.get("name") or "").strip()
    fmt = (platform.get("format") or "").lower()
    technical = _technical(idea)
    launch = _launch(idea)
    longform = _longform(idea)

    if not platform.get("active", 1):
        return {"suitable": False, "score": 0, "reason": "Platform is paused."}

    base = {
        "LinkedIn": 10,
        "Medium": 9,
        "Facebook": 8,
        "X (Twitter)": 8,
        "TikTok": 8,
        "YouTube Shorts": 8,
        "Instagram": 7,
        "Threads": 6,
        "Pinterest": 6,
        "Reddit": 5,
        "Dev.to": 7,
        "YouTube (long-form)": 6,
        "GitHub": 8,
        "Hacker News": 7,
        "Product Hunt": 7,
    }.get(name, 5)

    if name in ("GitHub", "Dev.to") and not technical:
        return {"suitable": False, "score": 0, "reason": "Requires a technical/developer angle."}
    if name == "Hacker News" and not (technical or launch):
        return {"suitable": False, "score": 0, "reason": "Best for technical or launch stories."}
    if name == "Product Hunt" and not launch:
        return {"suitable": False, "score": 0, "reason": "Best for product/launch stories."}
    if name == "YouTube (long-form)" and not (technical or longform):
        return {"suitable": False, "score": 0, "reason": "Best for deeper technical or long-form topics."}
    if name == "Instagram" and "story" in fmt:
        base = 5
    if technical:
        base += 1 if name in ("LinkedIn", "Medium", "Dev.to", "GitHub", "Hacker News") else 0
    if launch:
        base += 1 if name in ("Product Hunt", "X (Twitter)", "Facebook") else 0
    return {"suitable": True, "score": base, "reason": ""}


def select_platforms(platforms, idea, selected_ids=None, max_platforms=6, rng=None):
    active = [dict(p) for p in platforms if p.get("active", 1)]
    by_id = {int(p["id"]): p for p in active}
    selected, excluded = [], []
    if selected_ids:
        for pid in selected_ids:
            p = by_id.get(int(pid))
            if not p:
                excluded.append({"platform_id": pid, "reason": "Unknown or paused platform."})
                continue
            verdict = platform_suitability(p, idea)
            if verdict["suitable"]:
                selected.append(p)
            else:
                excluded.append({"platform_id": p["id"], "platform": p["name"], "reason": verdict["reason"]})
        return selected, excluded

    ranked = []
    for p in active:
        verdict = platform_suitability(p, idea)
        if verdict["suitable"]:
            ranked.append((verdict["score"], p))
        else:
            excluded.append({"platform_id": p["id"], "platform": p["name"], "reason": verdict["reason"]})
    ranked.sort(key=lambda item: (-item[0], item[1].get("tier") or "", item[1].get("name") or ""))
    selected = [p for _, p in ranked[:max_platforms]]
    return selected, excluded


def _hashtags(idea, brand, limit=6):
    raw = []
    raw.extend(_split_list(idea.get("tags")))
    raw.extend(_split_list(idea.get("pillar")))
    raw.extend(_split_list(brand.get("keywords")))
    # Add a few meaningful title words.
    for word in re.findall(r"[A-Za-z][A-Za-z0-9\-]{3,}", _topic(idea)):
        if word.lower() not in {"with", "from", "this", "that", "their", "about", "into", "your", "business"}:
            raw.append(word)
    tags = []
    for tag in (brand.get("approved_hashtags") or [])[:2]:
        if tag not in tags:
            tags.append(tag)
    for item in raw:
        cleaned = re.sub(r"[^A-Za-z0-9 ]", " ", item)
        words = [w for w in cleaned.split() if w]
        if not words:
            continue
        tag = "#" + "".join(w[:1].upper() + w[1:] for w in words[:4])
        if len(tag) > 2 and tag not in tags:
            tags.append(tag)
    return " ".join(tags[:limit])


def _opening(idea, platform, variant=0, approved=None):
    seed = f"{idea.get('id')}|{platform.get('name')}|{platform.get('format')}|{variant}"
    digest = int(hashlib.sha256(seed.encode("utf-8")).hexdigest(), 16)
    if approved and digest % 3 == 0:
        return approved[digest % len(approved)]
    return OPENINGS[digest % len(OPENINGS)].replace("{topic}", _topic(idea))


def _cta(brand, idea, variant=0):
    seed = f"{idea.get('id')}|{brand.get('company')}|{variant}"
    digest = int(hashlib.sha256(seed.encode("utf-8")).hexdigest(), 16)
    approved = brand.get("approved_ctas") or []
    if approved and digest % 2 == 0:
        cta = approved[digest % len(approved)]
    else:
        cta = CTAS[digest % len(CTAS)]
    if brand.get("positioning"):
        cta = cta + " " + brand["positioning"].split(".")[0].strip() + "."
    return cta


def _knowledge_paragraph(brand, knowledge):
    documents = knowledge.get("documents") or []
    if documents:
        uploaded = [item for item in documents if item.get("kind") == "document"]
        doc = uploaded[0] if uploaded else documents[0]
        snippet = _clean(doc.get("snippet"), 320)
        title = _clean(doc.get("title"))
        prefix = ("From our knowledge base (" + title + "): ") if title else "From our knowledge base: "
        return prefix + snippet
    services = _split_list(brand.get("services")) or _split_list(brand.get("products"))
    if services:
        joined = ", ".join(services[:3])
        joined = joined[:1].lower() + joined[1:] if joined else joined
        return (
            "At " + brand.get("company", "our team") +
            ", the closest parallel is the work we do around " +
            joined +
            ". The principle is the same: make the problem visible, define the response, and remove the step that depends on memory."
        )
    if brand.get("positioning"):
        return brand["positioning"]
    return ""


def _audience(brand, idea):
    audience = _clean(idea.get("target_audience")) or _clean(brand.get("audience"))
    if not audience:
        return "growing businesses"
    return audience.rstrip(".")


def _source_note(idea):
    parts = []
    if idea.get("source_title"):
        parts.append("Source: " + _clean(idea["source_title"]))
    if idea.get("source_name"):
        parts.append(_clean(idea["source_name"]))
    if idea.get("source_url"):
        parts.append(_clean(idea["source_url"]))
    return " · ".join(parts)


def _structured_notes(piece, idea):
    parts = []
    for key, label in (
        ("hook", "Hook"),
        ("script", "Script"),
        ("on_screen_text", "On-screen text"),
        ("caption", "Caption"),
        ("cta", "CTA"),
        ("hashtags", "Hashtags"),
        ("media_concept", "Media"),
        ("keywords", "Keywords"),
        ("tags", "Tags"),
    ):
        value = piece.get(key)
        if value:
            parts.append(label + ": " + str(value))
    if idea.get("source_title"):
        parts.append("Source: " + _clean(idea.get("source_title")))
    if idea.get("source_url"):
        parts.append("Source URL: " + _clean(idea.get("source_url")))
    return "\n".join(parts)


def _base_piece(platform, idea, brand, knowledge, variant):
    topic = _topic(idea)
    summary = _summary(idea)
    angle = _angle(idea)
    audience = _audience(brand, idea)
    company = brand.get("company") or "our team"
    knowledge_para = _knowledge_paragraph(brand, knowledge)
    CTA = _cta(brand, idea, variant)
    hashtags = _hashtags(idea, brand)
    return {
        "idea_id": idea.get("id"),
        "idea_title": idea.get("title") or topic,
        "platform_id": platform.get("id"),
        "platform_name": platform.get("name"),
        "format": platform.get("format") or "",
        "topic": topic,
        "summary": summary,
        "angle": angle,
        "audience": audience,
        "objective": _clean(idea.get("objective")),
        "company": company,
        "knowledge_para": knowledge_para,
        "cta": CTA,
        "hashtags": hashtags,
        "approved_hooks": brand.get("approved_hooks") or [],
        "variant": variant,
    }


def _linkedin(piece):
    topic = piece["topic"]
    body = f"""{_opening({"id": piece["idea_id"], "title": topic}, {"name": "LinkedIn", "format": "article"}, piece["variant"], piece.get("approved_hooks"))}

{piece["summary"]}

{f"The practical objective: {piece['objective']}." if piece.get("objective") else ""}

For {piece["audience"]}, the useful question is not whether this development is interesting. It is what it changes about how work gets done.

Three things worth taking away:

• **Speed matters more than size.** Small operational problems become expensive when they are allowed to compound. The earlier you can see a gap, the cheaper it is to close.
• **The angle matters.** {piece["angle"].capitalize()} is where the practical lesson sits. The headline gives you the topic; the operating model gives you the value.
• **Systems beat memory.** If the response depends on someone remembering to check, follow up or reorder, it will eventually fail. A simple system is more reliable than a heroic individual.

{piece["knowledge_para"]}

{piece["cta"]}"""
    return {
        "content_title": f"{topic}: a practical lesson for {piece['audience'].split(',')[0]}",
        "content": _body(body, 3200),
        "main_content": _body(body, 3200),
        "hook": body.split("\n\n")[0],
        "caption": piece["summary"][:220],
        "hashtags": piece["hashtags"],
        "media_concept": "Document carousel or a single image with the key takeaway.",
        "cta": piece["cta"],
    }


def _medium(piece):
    topic = piece["topic"]
    body = f"""{_opening({"id": piece["idea_id"], "title": topic}, {"name": "Medium", "format": "article"}, piece["variant"], piece.get("approved_hooks"))}

## Why this matters now

{piece["summary"]}

{f"The practical objective: {piece['objective']}." if piece.get("objective") else ""}

## The operational lens

For {piece["audience"]}, the interesting part is not the announcement itself. It is the operating principle underneath it: detect the problem early, respond quickly, and build a repeatable system instead of relying on heroics.

## What to take from it

**1. Make the problem visible early.**  
Most expensive problems were visible in the data before they became urgent. A dashboard, a simple alert or a weekly review can shorten the distance between "something is off" and "someone is fixing it".

**2. Choose the angle deliberately.**  
{piece["angle"].capitalize()} is a useful filter. It keeps the conversation tied to a real business outcome instead of drifting into generic commentary.

**3. Turn the lesson into a system.**  
A checklist, an automated follow-up or a clear owner is more durable than a good intention.

## Where this connects to our work

{piece["knowledge_para"] or "At " + piece["company"] + ", we build practical software, automation and business intelligence systems for growing organisations."}

## A practical next step

Pick one recurring operational problem in your business this week. Write down how you currently detect it, who responds, and how long it takes. If any of those answers depend on memory, that is the system to fix first.

{piece["cta"]}"""
    return {
        "content_title": f"{topic}: building the operating system around the headline",
        "content": _body(body, 6000),
        "main_content": _body(body, 6000),
        "hook": body.split("\n\n")[0],
        "caption": piece["summary"][:220],
        "hashtags": piece["hashtags"],
        "media_concept": "Article header image or a simple diagram of the operating loop.",
        "cta": piece["cta"],
        "tags": piece["hashtags"].replace("#", "").strip(),
    }


def _facebook(piece):
    topic = piece["topic"]
    body = f"""{_opening({"id": piece["idea_id"], "title": topic}, {"name": "Facebook", "format": "post"}, piece["variant"], piece.get("approved_hooks"))}

{piece["summary"]}

The useful lesson for {piece["audience"]} is simple: small operational problems rarely stay small. A missed follow-up, a stock-out or a reconciliation gap looks minor until it compounds.

So the question is: how quickly can you see it, and how quickly can you respond?

{piece["knowledge_para"]}

{piece["cta"]}"""
    return {
        "content_title": f"{topic} — what it means for growing businesses",
        "content": _body(body, 2400),
        "main_content": _body(body, 2400),
        "hook": body.split("\n\n")[0],
        "caption": _body(body, 2400),
        "hashtags": piece["hashtags"],
        "media_concept": "Link preview or a short summary image.",
        "cta": piece["cta"],
    }


def _x(piece):
    topic = piece["topic"]
    tweets = [
        f"1/ {topic} is worth more than a passing headline. The useful question is what it changes about how work gets done.",
        f"2/ The pattern: detect earlier, respond faster, build a system instead of relying on memory. That applies to {piece['audience']} too.",
        f"3/ {piece['angle'].capitalize()}. {piece['knowledge_para']}",
        f"4/ {piece['cta']} {piece['hashtags']}",
    ]
    body = "\n\n".join(tweets)
    return {
        "content_title": f"{topic} — a short thread",
        "content": body,
        "main_content": body,
        "hook": tweets[0],
        "caption": tweets[0],
        "hashtags": piece["hashtags"],
        "media_concept": "Optional simple graphic with the three-step takeaway.",
        "cta": piece["cta"],
    }


def _threads(piece):
    topic = piece["topic"]
    body = f"""{_opening({"id": piece["idea_id"], "title": topic}, {"name": "Threads", "format": "post"}, piece["variant"], piece.get("approved_hooks"))}

{piece["summary"]}

The part worth repeating: small problems compound. For {piece["audience"]}, the win is usually earlier visibility and a faster response, not more heroics.

{piece["cta"]}"""
    return {
        "content_title": f"{topic} — a quick thought",
        "content": _body(body, 900),
        "main_content": _body(body, 900),
        "hook": body.split("\n\n")[0],
        "caption": _body(body, 900),
        "hashtags": piece["hashtags"],
        "media_concept": "Optional image or screenshot.",
        "cta": piece["cta"],
    }


def _video(piece, platform_name, seconds="30"):
    topic = piece["topic"]
    hook = f"Most people see \"{topic}\" as a headline. Here's the operating lesson."
    script = (
        f"0-3s: Hook — {hook}\n"
        f"3-10s: Context — {piece['summary']}\n"
        f"10-20s: Insight — {piece['angle'].capitalize()}. Make the problem visible earlier and respond faster.\n"
        f"20-{seconds}s: Practical step — pick one recurring problem, write down how you detect it, who responds and how long it takes.\n"
        f"Close: {piece['cta']}"
    )
    on_screen = [
        "Small problems compound",
        "Detect earlier",
        "Respond faster",
        "Build the system",
    ]
    body = (
        "HOOK\n" + hook + "\n\n"
        "SCRIPT\n" + script + "\n\n"
        "ON-SCREEN TEXT\n" + " · ".join(on_screen) + "\n\n"
        "CAPTION\n" + _body(piece["summary"] + "\n\n" + piece["cta"], 700) + "\n\n"
        "HASHTAGS\n" + piece["hashtags"]
    )
    return {
        "content_title": f"{platform_name}: {topic}",
        "content": _body(body, 3000),
        "main_content": _body(body, 3000),
        "hook": hook,
        "script": script,
        "on_screen_text": " · ".join(on_screen),
        "caption": _body(piece["summary"] + "\n\n" + piece["cta"], 700),
        "hashtags": piece["hashtags"],
        "media_concept": "Vertical video with on-screen captions and quick cuts.",
        "cta": piece["cta"],
        "scene_suggestions": "Talking head, screen capture or a simple visual metaphor of a small problem spreading.",
    }


def _story(piece):
    topic = piece["topic"]
    body = (
        "STORY SEQUENCE\n"
        f"Slide 1: {topic}\n"
        f"Slide 2: {piece['summary']}\n"
        f"Slide 3: {piece['angle'].capitalize()}\n"
        f"Slide 4: {piece['cta']}\n\n"
        "POLL / QUESTION\n"
        f"What is the small operational problem you keep fixing manually?\n\n"
        "SUPPORTING TEXT\n"
        + piece["summary"][:240]
        + "\n\nHASHTAGS\n" + piece["hashtags"]
    )
    return {
        "content_title": f"Story: {topic}",
        "content": _body(body, 1600),
        "main_content": _body(body, 1600),
        "hook": topic,
        "caption": piece["summary"][:240],
        "hashtags": piece["hashtags"],
        "media_concept": "3-5 vertical story frames with a poll sticker.",
        "cta": piece["cta"],
    }


def _pinterest(piece):
    topic = piece["topic"]
    body = f"""{piece['summary']}

Practical takeaway: {piece['angle']}. For {piece['audience']}, the goal is to see operational problems earlier and respond before they compound.

{piece['cta']}"""
    return {
        "content_title": f"{topic}: practical notes for better operations",
        "content": _body(body, 1200),
        "main_content": _body(body, 1200),
        "hook": topic,
        "caption": _body(body, 500),
        "hashtags": piece["hashtags"],
        "keywords": ", ".join(_keywords({"title": topic})[:8]),
        "media_concept": "Vertical infographic or cheat-sheet pin with 3 practical takeaways.",
        "cta": piece["cta"],
    }


def _reddit(piece):
    topic = piece["topic"]
    body = f"""{topic}

{piece['summary']}

The part I keep coming back to is {piece['angle']}. For {piece['audience']}, that usually means the expensive problems were visible earlier than we admit.

{piece['knowledge_para']}

What has worked for you when you needed to spot a small operational problem before it became a big one?"""
    return {
        "content_title": f"What's your take on {topic.lower()}?",
        "content": _body(body, 2400),
        "main_content": _body(body, 2400),
        "hook": topic,
        "caption": _body(body, 400),
        "hashtags": "",
        "media_concept": "Text post or a simple screenshot.",
        "cta": "What has worked for you?",
    }


def _devto(piece):
    topic = piece["topic"]
    body = f"""# {topic}

## Why this caught my attention

{piece['summary']}

## The engineering angle

{piece['angle'].capitalize()}.

## A practical pattern

1. Make the signal visible.
2. Define the response owner and the trigger.
3. Remove the manual step that depends on memory.

{piece['knowledge_para']}

## What I would explore next

Build a tiny prototype or checklist that makes the current failure mode visible. Measure how long it takes to detect and respond. That baseline is more useful than another dashboard nobody checks.

{piece['cta']}"""
    return {
        "content_title": f"{topic}: a practical engineering note",
        "content": _body(body, 5000),
        "main_content": _body(body, 5000),
        "hook": topic,
        "caption": piece["summary"][:220],
        "hashtags": piece["hashtags"],
        "media_concept": "Code snippet or architecture sketch.",
        "cta": piece["cta"],
        "tags": "engineering, automation, systems",
    }


def _github(piece):
    topic = piece["topic"]
    body = f"""## {topic}

### Context
{piece['summary']}

### Why this matters
{piece['angle'].capitalize()} is a concrete engineering concern: make the failure mode visible, define the trigger, and automate the response.

### Implementation notes
- Identify the signal or event that indicates the problem.
- Define the expected response and the owner.
- Add a small automated check or workflow where it reduces manual follow-up.
- Document the fallback path so the system degrades predictably.

### Open questions
- What data is available, and how fresh is it?
- Which steps still require human judgement?
- How will we know the system is working?

{piece['cta']}"""
    return {
        "content_title": f"{topic}: technical notes",
        "content": _body(body, 4000),
        "main_content": _body(body, 4000),
        "hook": topic,
        "caption": piece["summary"][:220],
        "hashtags": "",
        "media_concept": "Architecture sketch or README section.",
        "cta": piece["cta"],
    }


def _hackernews(piece):
    topic = piece["topic"]
    body = f"""{topic}

{piece['summary']}

We have been looking at the same pattern in our engineering work: the expensive failures are usually visible early if the signal is instrumented and someone owns the response.

{piece['knowledge_para']}

Curious how others are approaching this. What has actually worked in practice?"""
    return {
        "content_title": f"{topic} — discussion",
        "content": _body(body, 1800),
        "main_content": _body(body, 1800),
        "hook": topic,
        "caption": _body(body, 300),
        "hashtags": "",
        "media_concept": "Text post with a short factual title.",
        "cta": "What has worked in practice?",
    }


def _producthunt(piece):
    topic = piece["topic"]
    body = f"""{topic}

{piece['summary']}

What makes it useful: {piece['angle']}.

{piece['knowledge_para']}

{piece['cta']}"""
    return {
        "content_title": f"{topic} — launch notes",
        "content": _body(body, 1600),
        "main_content": _body(body, 1600),
        "hook": topic,
        "caption": _body(body, 400),
        "hashtags": piece["hashtags"],
        "media_concept": "Product screenshot or maker-style launch image.",
        "cta": piece["cta"],
    }


BUILDERS = {
    "LinkedIn": _linkedin,
    "Medium": _medium,
    "Facebook": _facebook,
    "X (Twitter)": _x,
    "Threads": _threads,
    "Pinterest": _pinterest,
    "Reddit": _reddit,
    "Dev.to": _devto,
    "GitHub": _github,
    "Hacker News": _hackernews,
    "Product Hunt": _producthunt,
}


def build_piece(platform, idea, brand, knowledge, variant=0):
    base = _base_piece(platform, idea, brand, knowledge, variant)
    name = platform.get("name") or ""
    fmt = (platform.get("format") or "").lower()
    if name in ("TikTok", "YouTube Shorts"):
        built = _video(base, name)
    elif name == "Instagram" and "story" in fmt:
        built = _story(base)
    elif name == "YouTube (long-form)":
        built = _medium(base)
        built["content_title"] = f"{base['topic']}: a deeper walkthrough"
    else:
        builder = BUILDERS.get(name)
        built = builder(base) if builder else _facebook(base)
    merged = dict(base)
    merged.update(built)
    merged["notes"] = _structured_notes(merged, idea)
    merged["knowledge_used"] = knowledge.get("sources", [])
    merged["source_note"] = _source_note(idea)
    merged["warnings"] = []
    if not _clean(idea.get("description")):
        merged["warnings"].append("The idea description is thin; the draft relies more on the title and notes.")
    if not knowledge.get("documents"):
        merged["warnings"].append("No matching knowledge-base documents were found; draft grounded in the idea and company profile.")
    avoid = [item.strip().lower() for item in re.split(r"[,\n;]+", brand.get("avoid") or "") if item.strip()]
    body = (merged.get("content") or "") + " " + (merged.get("content_title") or "")
    found_avoid = [item for item in avoid if item in body.lower()]
    if found_avoid:
        merged["warnings"].append("Contains words flagged in brand guidelines: " + ", ".join(found_avoid[:4]) + ".")
    return merged


def _parse_time(value):
    text = _clean(value)
    return text if TIME_RE.match(text) else ""


def _preferred_weekdays(value):
    text = str(value or "").lower()
    return {WEEKDAYS.index(day) for day in WEEKDAYS if re.search(r"\b" + day, text)}


def _frequency_gap(frequency):
    text = str(frequency or "").lower()
    if "week" in text:
        return 5
    if "daily" in text:
        return 0
    if "ongoing" in text or "as needed" in text:
        return 1
    return 0


def _date_range(start, end):
    today = date.today()
    try:
        start_d = date.fromisoformat(start) if start else today
    except ValueError:
        start_d = today
    try:
        end_d = date.fromisoformat(end) if end else start_d + timedelta(days=27)
    except ValueError:
        end_d = start_d + timedelta(days=27)
    if start_d < today:
        start_d = today
    if end_d < start_d:
        end_d = start_d
    if (end_d - start_d).days > 120:
        end_d = start_d + timedelta(days=120)
    return start_d, end_d


def _platform_key(name):
    return _clean(name).lower()


def _slot_key(platform_id, platform_name):
    return _platform_key(platform_name) or f"id:{platform_id}"


def _window_task_state(db, org_id, start_d, end_d):
    """Load calendar occupancy for a date range.

    Soft-deleted rows still reserve their platform/date slot because the unique
    database constraint applies to them too.
    """
    rows = db.execute(
        """
        SELECT dt.task_date, dt.platform_id, dt.idea_id, dt.best_time, dt.deleted,
               p.name AS platform_name
        FROM daily_tasks dt
        LEFT JOIN platforms p ON p.id = dt.platform_id
        WHERE dt.org_id = ? AND dt.task_date BETWEEN ? AND ?
        """,
        (org_id, start_d.isoformat(), end_d.isoformat()),
    ).fetchall()
    counts = {}
    platforms_on = {}
    ideas_on = {}
    times_on = {}
    platform_dates = {}
    for row in rows:
        key = row["task_date"]
        if not key:
            continue
        slot = _slot_key(row["platform_id"], row["platform_name"])
        if slot:
            platforms_on.setdefault(key, set()).add(slot)
        if not row["deleted"]:
            counts[key] = counts.get(key, 0) + 1
            if slot:
                platform_dates.setdefault(slot, set()).add(key)
            if row["idea_id"]:
                ideas_on.setdefault(key, set()).add(int(row["idea_id"]))
            if row["best_time"]:
                times_on.setdefault(key, set()).add(_clean(row["best_time"]))
    return counts, platforms_on, ideas_on, times_on, platform_dates


def _scheduled_idea_platforms(db, org_id):
    """Pairs that already exist in the calendar, regardless of date."""
    rows = db.execute(
        """
        SELECT dt.idea_id, dt.platform_id, p.name AS platform_name
        FROM daily_tasks dt
        LEFT JOIN platforms p ON p.id = dt.platform_id
        WHERE dt.org_id = ? AND dt.deleted = 0 AND dt.idea_id IS NOT NULL
        """,
        (org_id,),
    ).fetchall()
    taken = set()
    for row in rows:
        idea_id = int(row["idea_id"])
        if row["platform_id"] is not None:
            taken.add(("id", idea_id, int(row["platform_id"])))
        name = _platform_key(row["platform_name"])
        if name:
            taken.add(("name", idea_id, name))
    return taken


def _idea_platform_taken(taken, idea_id, platform_id, platform_name):
    if idea_id is None:
        return False
    idea_id = int(idea_id)
    if platform_id is not None and ("id", idea_id, int(platform_id)) in taken:
        return True
    name = _platform_key(platform_name)
    return bool(name and ("name", idea_id, name) in taken)


def _remember_idea_platform(taken, idea_id, platform_id, platform_name):
    if idea_id is None:
        return
    idea_id = int(idea_id)
    if platform_id is not None:
        taken.add(("id", idea_id, int(platform_id)))
    name = _platform_key(platform_name)
    if name:
        taken.add(("name", idea_id, name))


def _slot_available(day, slot, counts, platforms_on, platform_dates, gap, max_per_day):
    key = day.isoformat()
    if key < date.today().isoformat():
        return False
    if slot in platforms_on.get(key, set()):
        return False
    if counts.get(key, 0) >= max_per_day:
        return False
    if gap:
        for existing in platform_dates.get(slot, set()):
            try:
                existing_d = date.fromisoformat(existing)
            except ValueError:
                continue
            if abs((day - existing_d).days) < gap:
                return False
    return True


def schedule_pieces(db, org_id, pieces, start, end, max_per_day=1, seed=None):
    start_d, end_d = _date_range(start, end)
    days = [start_d + timedelta(days=i) for i in range((end_d - start_d).days + 1)]
    if not days:
        return pieces, []

    counts, platforms_on, ideas_on, times_on, _platform_dates = _window_task_state(
        db, org_id, start_d, end_d
    )
    taken = _scheduled_idea_platforms(db, org_id)

    platform_last = {}
    conflicts = []
    max_per_day = max(1, min(4, int(max_per_day or 1)))

    for piece in pieces:
        platform_id = int(piece["platform_id"])
        platform_name = piece.get("platform_name")
        slot = _slot_key(platform_id, platform_name)
        idea_id = int(piece["idea_id"]) if piece.get("idea_id") else None
        preferred = _preferred_weekdays(piece.get("best_time"))
        gap = _frequency_gap(piece.get("frequency"))

        if _idea_platform_taken(taken, idea_id, platform_id, platform_name):
            reason = "This idea is already scheduled on this platform."
            conflicts.append({
                "idea_id": idea_id,
                "platform_id": platform_id,
                "platform": platform_name,
                "reason": reason,
            })
            piece["task_date"] = ""
            piece["scheduling_conflict"] = reason
            continue

        candidates = []
        for d in days:
            key = d.isoformat()
            if not _slot_available(d, slot, counts, platforms_on, _platform_dates, gap, max_per_day):
                continue
            if gap and platform_id in platform_last:
                if (d - platform_last[platform_id]).days < gap:
                    continue
            same_idea = 1 if idea_id in ideas_on.get(key, set()) else 0
            pref_penalty = 0 if (not preferred or d.weekday() in preferred) else 1
            candidates.append((same_idea, counts.get(key, 0), pref_penalty, d))

        if not candidates:
            reason = "No available date respected the platform frequency and daily capacity."
            conflicts.append({
                "idea_id": idea_id,
                "platform_id": platform_id,
                "platform": platform_name,
                "reason": reason,
            })
            piece["task_date"] = ""
            piece["scheduling_conflict"] = reason
            continue

        chosen = min(candidates)[3]
        key = chosen.isoformat()
        piece["task_date"] = key
        piece.pop("scheduling_conflict", None)
        counts[key] = counts.get(key, 0) + 1
        platforms_on.setdefault(key, set()).add(slot)
        _platform_dates.setdefault(slot, set()).add(key)
        if idea_id:
            ideas_on.setdefault(key, set()).add(idea_id)
            _remember_idea_platform(taken, idea_id, platform_id, platform_name)
        platform_last[platform_id] = chosen

        preferred_time = _parse_time(piece.get("best_time"))
        if preferred_time:
            if preferred_time in times_on.get(key, set()):
                base_h, base_m = map(int, preferred_time.split(":"))
                for offset in range(15, 121, 15):
                    total = base_h * 60 + base_m + offset
                    if total >= 24 * 60:
                        break
                    candidate_time = f"{total // 60:02d}:{total % 60:02d}"
                    if candidate_time not in times_on.get(key, set()):
                        preferred_time = candidate_time
                        break
                else:
                    preferred_time = ""
            piece["best_time"] = preferred_time
            if preferred_time:
                times_on.setdefault(key, set()).add(preferred_time)
        else:
            piece["best_time"] = ""

    return pieces, conflicts



def generate_package(db, org_id, idea_ids, platform_ids=None, start=None, end=None,
                     max_per_day=1, max_platforms_per_idea=6, seed=None, group_id=None):
    group_id = group_id or uuid.uuid4().hex
    brand = load_brand(db, org_id)
    platforms = [
        dict(r) for r in db.execute(
            "SELECT id, name, format, frequency, best_time, tier, active "
            "FROM platforms WHERE org_id = ? ORDER BY tier, name, id",
            (org_id,),
        ).fetchall()
    ]
    placeholders = ",".join(["?"] * len(idea_ids))
    ideas = db.execute(
        f"SELECT * FROM content_ideas WHERE org_id = ? AND id IN ({placeholders})",
        [org_id] + [int(i) for i in idea_ids],
    ).fetchall()
    idea_map = {int(r["id"]): dict(r) for r in ideas}

    all_warnings = []
    excluded_platforms = []
    pieces = []

    for idea_id in idea_ids:
        idea = idea_map.get(int(idea_id))
        if not idea:
            all_warnings.append(f"Idea #{idea_id} was not found in this organization and was skipped.")
            continue
        knowledge = retrieve_knowledge(db, org_id, idea)
        selected, excluded = select_platforms(
            platforms, idea, platform_ids, max_platforms=max_platforms_per_idea
        )
        for item in excluded:
            item["idea_id"] = idea.get("id")
            item["idea_title"] = idea.get("title")
            excluded_platforms.append(item)
        if not selected:
            all_warnings.append(f"No suitable platforms were found for idea “{idea.get('title')}”.")
            continue
        for idx, platform in enumerate(selected):
            variant = int(hashlib.sha256(
                f"{group_id}|{idea_id}|{platform['id']}|{idx}".encode("utf-8")
            ).hexdigest()[:8], 16)
            piece = build_piece(platform, idea, brand, knowledge, variant)
            piece["content_group"] = group_id
            piece["frequency"] = platform.get("frequency") or ""
            piece["best_time"] = platform.get("best_time") or ""
            pieces.append(piece)

    pieces, conflicts = schedule_pieces(
        db, org_id, pieces, start, end, max_per_day=max_per_day, seed=seed or group_id
    )
    window_start, window_end = _date_range(start, end)
    return {
        "ok": True,
        "group_id": group_id,
        "pieces": pieces,
        "conflicts": conflicts,
        "warnings": all_warnings,
        "excluded_platforms": excluded_platforms,
        "window": {"start": window_start.isoformat(), "end": window_end.isoformat()},
        "max_per_day": max(1, min(4, int(max_per_day or 1))),
        "brand": {"company": brand.get("company"), "voice": brand.get("voice")},
    }


def _slot_block_reason(day, slot, counts, platforms_on, platform_dates, gap, max_per_day):
    key = day.isoformat()
    if key < date.today().isoformat():
        return "Past dates cannot receive content."
    if slot in platforms_on.get(key, set()):
        return "This platform already has an entry on that date."
    if counts.get(key, 0) >= max_per_day:
        return "Daily capacity is full on that date."
    if gap:
        for existing in platform_dates.get(slot, set()):
            try:
                existing_d = date.fromisoformat(existing)
            except ValueError:
                continue
            if abs((day - existing_d).days) < gap:
                return "This platform is scheduled too close to another date."
    return "No available date."


def insert_package(db, org_id, group_id, pieces, window_end=None, max_per_day=1,
                   auto_reschedule=True, extend_days=AUTO_RESCHEDULE_EXTENSION_DAYS):
    inserted = []
    conflicts = []
    idea_ids = set()
    now = datetime.utcnow().isoformat()
    max_per_day = max(1, min(4, int(max_per_day or 1)))
    try:
        extend_days = max(0, min(365, int(
            AUTO_RESCHEDULE_EXTENSION_DAYS if extend_days is None else extend_days
        )))
    except (TypeError, ValueError):
        extend_days = AUTO_RESCHEDULE_EXTENSION_DAYS

    requested_days = []
    for piece in pieces:
        try:
            requested_days.append(date.fromisoformat(_clean(piece.get("task_date"))))
        except (TypeError, ValueError):
            continue
    today = date.today()
    earliest = min(requested_days) if requested_days else today
    if earliest < today:
        earliest = today
    fallback_end = max(requested_days) if requested_days else today
    try:
        window_end_d = date.fromisoformat(_clean(window_end)) if window_end else fallback_end
    except (TypeError, ValueError):
        window_end_d = fallback_end
    if window_end_d < fallback_end:
        window_end_d = fallback_end
    search_end = window_end_d + timedelta(days=extend_days)

    state_start = earliest - timedelta(days=14)
    counts, platforms_on, _ideas_on, _times_on, platform_dates = _window_task_state(
        db, org_id, state_start, search_end
    )
    taken = _scheduled_idea_platforms(db, org_id)

    for piece in pieces:
        idea_id = piece.get("idea_id")
        platform_id = piece.get("platform_id")
        title = _clean(piece.get("content_title") or piece.get("title") or "Scheduled content")
        content = str(piece.get("content") or piece.get("main_content") or "").strip()
        notes = str(piece.get("notes") or "").strip()
        best_time = _parse_time(piece.get("best_time"))
        try:
            idea_id = int(idea_id)
            platform_id = int(platform_id)
            requested_day = date.fromisoformat(_clean(piece.get("task_date")))
        except (TypeError, ValueError):
            conflicts.append({"piece": title, "reason": "Invalid idea, platform or date."})
            continue
        if requested_day < today:
            conflicts.append({"piece": title, "reason": "Past dates cannot receive content."})
            continue
        if not content:
            conflicts.append({"piece": title, "reason": "Content is empty."})
            continue
        platform = db.execute(
            "SELECT id, name, frequency FROM platforms WHERE id = ? AND org_id = ?",
            (platform_id, org_id),
        ).fetchone()
        if not platform:
            conflicts.append({"piece": title, "reason": "Platform not found for this organization."})
            continue
        idea = db.execute(
            "SELECT id, title FROM content_ideas WHERE id = ? AND org_id = ?",
            (idea_id, org_id),
        ).fetchone()
        if not idea:
            conflicts.append({"piece": title, "reason": "Idea not found for this organization."})
            continue

        slot = _slot_key(platform_id, platform["name"])
        gap = _frequency_gap(piece.get("frequency") or platform["frequency"])

        if _idea_platform_taken(taken, idea_id, platform_id, platform["name"]):
            conflicts.append({
                "piece": title,
                "platform": platform["name"],
                "date": requested_day.isoformat(),
                "reason": "This idea is already scheduled on this platform.",
            })
            continue

        chosen = requested_day
        if not _slot_available(chosen, slot, counts, platforms_on, platform_dates, gap, max_per_day):
            if not auto_reschedule:
                conflicts.append({
                    "piece": title,
                    "platform": platform["name"],
                    "date": chosen.isoformat(),
                    "reason": _slot_block_reason(
                        chosen, slot, counts, platforms_on, platform_dates, gap, max_per_day
                    ),
                })
                continue
            chosen = None
            day = requested_day
            while day <= search_end:
                if _slot_available(day, slot, counts, platforms_on, platform_dates, gap, max_per_day):
                    chosen = day
                    break
                day += timedelta(days=1)
            if chosen is None:
                conflicts.append({
                    "piece": title,
                    "platform": platform["name"],
                    "date": requested_day.isoformat(),
                    "reason": "No available date within the scheduling window or its extension.",
                })
                continue

        task_date_iso = chosen.isoformat()
        note_lines = []
        if notes:
            note_lines.append(notes)
        note_lines.append(f"Generated from idea #{idea_id}: {idea['title']}")
        if piece.get("variant") is not None:
            note_lines.append(f"Content group: {group_id}")
        if piece.get("knowledge_used"):
            titles = ", ".join(str(k.get("title")) for k in piece["knowledge_used"] if k.get("title"))
            if titles:
                note_lines.append("Grounding: " + titles)

        cur = db.execute(
            """
            INSERT INTO daily_tasks
            (org_id, task_date, platform_id, idea_id, status, title, content, notes, best_time, content_group)
            VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)
            """,
            (
                org_id, task_date_iso, platform_id, idea_id, title, content,
                "\n".join(note_lines), best_time, group_id,
            ),
        )
        task_id = cur.lastrowid
        db.execute(
            "INSERT INTO content_idea_usage (org_id, idea_id, task_id, task_date, platform_id, used_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (org_id, idea_id, task_id, task_date_iso, platform_id, now),
        )
        counts[task_date_iso] = counts.get(task_date_iso, 0) + 1
        platforms_on.setdefault(task_date_iso, set()).add(slot)
        platform_dates.setdefault(slot, set()).add(task_date_iso)
        _remember_idea_platform(taken, idea_id, platform_id, platform["name"])
        inserted.append({
            "task_id": task_id,
            "idea_id": idea_id,
            "platform": platform["name"],
            "task_date": task_date_iso,
            "original_date": requested_day.isoformat(),
            "moved": chosen != requested_day,
        })
        idea_ids.add(idea_id)

    for idea_id in idea_ids:
        first_task = db.execute(
            "SELECT id FROM daily_tasks WHERE org_id = ? AND idea_id = ? AND deleted = 0 "
            "ORDER BY id LIMIT 1",
            (org_id, idea_id),
        ).fetchone()
        db.execute(
            "UPDATE content_ideas SET status = 'scheduled', converted_task_id = COALESCE(converted_task_id, ?), "
            "updated_at = ? WHERE id = ? AND org_id = ?",
            (first_task["id"] if first_task else None, now, idea_id, org_id),
        )
    db.commit()

    return {
        "ok": True,
        "inserted": inserted,
        "conflicts": conflicts,
        "count": len(inserted),
        "group_id": group_id,
        "window": {"end": window_end_d.isoformat(), "extension_days": extend_days},
    }


def generate_piece(db, org_id, idea_id, platform_id, variant=None, content_group=None):
    """Generate a single platform piece for preview/regeneration."""
    idea = db.execute(
        "SELECT * FROM content_ideas WHERE id = ? AND org_id = ?", (idea_id, org_id)
    ).fetchone()
    if not idea:
        return None
    platform = db.execute(
        "SELECT id, name, format, frequency, best_time, tier, active "
        "FROM platforms WHERE id = ? AND org_id = ?",
        (platform_id, org_id),
    ).fetchone()
    if not platform:
        return None
    idea = dict(idea)
    platform = dict(platform)
    brand = load_brand(db, org_id)
    knowledge = retrieve_knowledge(db, org_id, idea)
    if variant is None:
        variant = int(hashlib.sha256(
            f"{idea_id}|{platform_id}|{datetime.utcnow().timestamp()}".encode("utf-8")
        ).hexdigest()[:8], 16)
    piece = build_piece(platform, idea, brand, knowledge, variant)
    try:
        from . import llm_writer
        piece, llm_info = llm_writer.rewrite_piece(
            db, org_id, platform, idea, brand, knowledge, piece
        )
        if llm_info.get("used"):
            piece["notes"] = _structured_notes(piece, idea)
            piece["generator"] = "llm"
        else:
            piece["generator"] = "rule"
            if llm_info.get("error"):
                piece.setdefault("warnings", []).append(
                    "AI assist unavailable; used the deterministic draft. " + llm_info["error"][:180]
                )
    except Exception as exc:  # noqa: BLE001 - never break generation on AI errors
        piece["generator"] = "rule"
        piece.setdefault("warnings", []).append("AI assist skipped: " + str(exc)[:180])
    piece["content_group"] = content_group or uuid.uuid4().hex
    piece["frequency"] = platform.get("frequency") or ""
    piece["best_time"] = platform.get("best_time") or ""
    piece["task_date"] = ""
    return piece
