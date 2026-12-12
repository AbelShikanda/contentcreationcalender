"""LLM-assisted content and idea generation with deterministic fallbacks."""
from __future__ import annotations

from .llm_config import is_ready, load_llm_settings, record_usage, usage_today
from .llm_provider import LLMError, complete_json

CONTENT_FIELDS = (
    "content_title",
    "content",
    "hook",
    "caption",
    "script",
    "cta",
    "hashtags",
    "media_concept",
    "scene_suggestions",
    "angle",
)

CONTENT_SYSTEM = (
    "You are a senior social media copywriter. Write platform-native content "
    "that is specific, grounded, and useful. Never invent facts, statistics, "
    "names, or quotes that are not in the supplied context. Respect the brand "
    "voice and avoid the listed forbidden terms. Return only valid JSON."
)

IDEA_SYSTEM = (
    "You are a content strategist. Propose original, specific content ideas "
    "grounded in the supplied company profile and signals. Do not repeat the "
    "existing titles. Return only valid JSON."
)


def _content_limit(db, org_id):
    row = db.execute(
        "SELECT max_generations_per_day FROM generation_settings WHERE org_id = ?",
        (org_id,),
    ).fetchone()
    if row is None or row["max_generations_per_day"] in (None, ""):
        return 10
    return int(row["max_generations_per_day"] or 0)


def _knowledge_text(knowledge, limit=3):
    lines = []
    for doc in (knowledge or {}).get("documents", [])[:limit]:
        snippet = (doc.get("snippet") or "").strip()
        title = (doc.get("title") or "").strip()
        if snippet or title:
            lines.append("- %s: %s" % (title or "Reference", snippet[:420]))
    return "\n".join(lines)


def rewrite_piece(db, org_id, platform, idea, brand, knowledge, piece):
    """Rewrite a deterministic piece with the LLM. Returns (piece, info)."""
    settings = load_llm_settings(db, org_id)
    info = {"used": False, "error": "", "reason": ""}
    if not is_ready(settings) or not settings.get("use_content"):
        info["reason"] = "disabled"
        return piece, info
    limit = _content_limit(db, org_id)
    if limit and usage_today(db, org_id, "content") >= limit:
        info["reason"] = "cap"
        return piece, info
    prompt = {
        "company": brand.get("company") or "",
        "brand_voice": brand.get("voice") or brand.get("style") or "",
        "audience": brand.get("audience") or idea.get("target_audience") or "",
        "positioning": brand.get("positioning") or "",
        "services": brand.get("services") or brand.get("products") or "",
        "forbidden_terms": brand.get("avoid") or "",
        "platform": platform.get("name") or "",
        "format": platform.get("format") or "",
        "idea_title": idea.get("title") or "",
        "idea_description": (idea.get("description") or "")[:800],
        "angle": idea.get("content_angle") or "",
        "objective": idea.get("objective") or "",
        "knowledge": _knowledge_text(knowledge),
        "deterministic_draft": (piece.get("content") or "")[:1600],
        "instructions": (
            "Improve the draft for this platform. Keep the same substance and "
            "facts. Return JSON with any of these keys you can improve: "
            + ", ".join(CONTENT_FIELDS)
            + ". content_title is a short headline; content is the main post "
            "text; hook is the opening line; caption/script/scene_suggestions/"
            "media_concept are for video or visual formats; hashtags is a "
            "space-separated string."
        ),
    }
    import json as _json
    user = _json.dumps(prompt, ensure_ascii=False)
    try:
        data, result = complete_json(settings, CONTENT_SYSTEM, user, fallback=None)
    except LLMError as exc:
        info["error"] = str(exc)
        record_usage(db, org_id, "content", settings.get("model"), status="error")
        return piece, info
    if not isinstance(data, dict):
        info["error"] = "Model did not return a JSON object"
        record_usage(db, org_id, "content", settings.get("model"), status="parse_error")
        return piece, info
    improved = dict(piece)
    changed = False
    for field in CONTENT_FIELDS:
        value = data.get(field)
        if isinstance(value, str) and value.strip():
            improved[field] = value.strip()
            changed = True
    if not changed:
        info["error"] = "Model returned no usable fields"
        record_usage(db, org_id, "content", settings.get("model"), status="empty")
        return piece, info
    improved["llm_generated"] = True
    improved["llm_model"] = result.model
    record_usage(
        db, org_id, "content", result.model,
        tokens_in=result.tokens_in, tokens_out=result.tokens_out,
    )
    info["used"] = True
    return improved, info


def suggest_ideas(db, org_id, profile, company, audience, industry, existing_titles, limit=5):
    """Ask the model for extra grounded ideas. Returns (ideas, info)."""
    settings = load_llm_settings(db, org_id)
    info = {"used": False, "error": "", "reason": ""}
    if not is_ready(settings) or not settings.get("use_ideas"):
        info["reason"] = "disabled"
        return [], info
    cap = int(settings.get("intel_daily_cap") or 0)
    if cap and usage_today(db, org_id, "ideas") >= cap:
        info["reason"] = "cap"
        return [], info
    signals = []
    for row in db.execute(
        """
        SELECT ga.title, ga.description, m.relevance_score
        FROM organization_activity_matches m
        JOIN global_activities ga ON ga.id = m.activity_id
        WHERE m.org_id = ? AND COALESCE(m.dismissed_at, '') = ''
        ORDER BY m.relevance_score DESC LIMIT 8
        """,
        (org_id,),
    ).fetchall():
        signals.append({
            "title": row["title"] or "",
            "summary": (row["description"] or "")[:300],
            "relevance": row["relevance_score"] or 0,
        })
    topics = [
        row["topic"]
        for row in db.execute(
            "SELECT topic FROM company_watch_topics WHERE org_id = ? AND active = 1 LIMIT 10",
            (org_id,),
        ).fetchall()
    ]
    prompt = {
        "company": company,
        "audience": audience,
        "industry": industry,
        "description": (profile.get("company_description") or "")[:700],
        "products": profile.get("products") or "",
        "services": profile.get("services") or "",
        "usps": profile.get("unique_selling_points") or "",
        "pillars": [
            row["name"]
            for row in db.execute(
                "SELECT name FROM company_content_pillars WHERE org_id = ? AND active = 1",
                (org_id,),
            ).fetchall()
        ],
        "watch_topics": topics,
        "signals": signals,
        "avoid_titles": list(existing_titles)[:40],
        "count": limit,
        "instructions": (
            "Return JSON {\"ideas\": [{\"title\", \"description\", "
            "\"content_angle\", \"pillar\", \"priority\"}]} with exactly the "
            "requested number of distinct ideas. priority is high, medium, or low."
        ),
    }
    import json as _json
    try:
        data, result = complete_json(settings, IDEA_SYSTEM, _json.dumps(prompt, ensure_ascii=False), fallback=None)
    except LLMError as exc:
        info["error"] = str(exc)
        record_usage(db, org_id, "ideas", settings.get("model"), status="error")
        return [], info
    items = (data or {}).get("ideas") if isinstance(data, dict) else None
    if not isinstance(items, list):
        info["error"] = "Model did not return an ideas list"
        record_usage(db, org_id, "ideas", settings.get("model"), status="parse_error")
        return [], info
    cleaned = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        priority = str(item.get("priority") or "medium").lower()
        if priority not in ("high", "medium", "low"):
            priority = "medium"
        cleaned.append({
            "title": title[:180],
            "description": str(item.get("description") or "").strip()[:600],
            "content_angle": str(item.get("content_angle") or "").strip()[:600],
            "pillar": str(item.get("pillar") or "").strip()[:120],
            "priority": priority,
            "source_kind": "llm",
            "source_id": None,
            "source_title": "",
            "source_name": "AI suggestion",
            "source_url": "",
            "intelligence_match_id": None,
        })
    if not cleaned:
        info["error"] = "Model returned no usable ideas"
        record_usage(db, org_id, "ideas", settings.get("model"), status="empty")
        return [], info
    record_usage(
        db, org_id, "ideas", result.model,
        tokens_in=result.tokens_in, tokens_out=result.tokens_out,
    )
    info["used"] = True
    return cleaned[:limit], info
