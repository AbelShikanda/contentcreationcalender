"""On-demand AI analysis for the market-intelligence workspace.

Every function is gated by the LLM settings and the per-day intelligence cap,
and degrades to ``{"ok": False, "reason": ...}`` instead of raising.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from .llm_config import is_ready, load_llm_settings, record_usage, usage_today
from .llm_provider import LLMError, complete_json

SIGNAL_SYSTEM = (
    "You are a market-intelligence analyst. Summarize and classify supplied "
    "news signals precisely. Do not invent facts. Return only valid JSON."
)
ANALYSIS_SYSTEM = (
    "You are a content strategist assessing news relevance for a company. "
    "Score objectively against the company profile and explain the practical "
    "angle. Return only valid JSON."
)
BRIEF_SYSTEM = (
    "You are a market-intelligence editor. Write a concise, factual brief from "
    "the supplied signals. Avoid speculation and invented statistics. Return "
    "only valid JSON."
)
TOPIC_SYSTEM = (
    "You are a monitoring strategist. Suggest specific watch topics that would "
    "surface useful news for this company. Return only valid JSON."
)
OPPORTUNITY_SYSTEM = (
    "You are a content planner. Turn supplied intelligence into concrete, "
    "grounded content opportunities. Return only valid JSON."
)


def _guard(db, org_id):
    settings = load_llm_settings(db, org_id)
    if not is_ready(settings) or not settings.get("use_intelligence"):
        return settings, "disabled"
    cap = int(settings.get("intel_daily_cap") or 0)
    if cap and usage_today(db, org_id, "intelligence") >= cap:
        return settings, "cap"
    return settings, ""


def _call(db, org_id, settings, system, prompt):
    try:
        data, result = complete_json(settings, system, json.dumps(prompt, ensure_ascii=False), fallback=None)
    except LLMError as exc:
        record_usage(db, org_id, "intelligence", settings.get("model"), status="error")
        return None, str(exc), None
    if not isinstance(data, dict):
        record_usage(db, org_id, "intelligence", settings.get("model"), status="parse_error")
        return None, "Model did not return a JSON object", None
    record_usage(
        db, org_id, "intelligence", result.model,
        tokens_in=result.tokens_in, tokens_out=result.tokens_out,
    )
    return data, "", result


def _profile_summary(db, org_id):
    row = db.execute("SELECT * FROM company_profiles WHERE org_id = ?", (org_id,)).fetchone()
    if not row:
        return {}
    keys = (
        "company_name", "company_description", "industry", "sub_industry",
        "target_audience", "products", "services", "unique_selling_points",
        "brand_positioning", "competitors", "industry_keywords", "operating_region",
    )
    return {k: (row[k] or "") for k in keys if k in row.keys()}


def _keywords(db, org_id):
    topics = db.execute(
        "SELECT topic FROM company_watch_topics WHERE org_id = ? AND active = 1",
        (org_id,),
    ).fetchall()
    return [r["topic"] for r in topics if r["topic"]]


def enrich_activities(db, org_id, activity_ids=None, limit=10):
    settings, reason = _guard(db, org_id)
    if reason:
        return {"ok": False, "reason": reason}
    params = [org_id]
    sql = (
        "SELECT ga.*, m.relevance_score FROM global_activities ga "
        "LEFT JOIN organization_activity_matches m "
        "ON m.activity_id = ga.id AND m.org_id = ? "
        "WHERE ga.status = 'active'"
    )
    if activity_ids:
        placeholders = ",".join(["?"] * len(activity_ids))
        sql += " AND ga.id IN (%s)" % placeholders
        params.extend(int(i) for i in activity_ids)
    else:
        sql += " AND COALESCE(ga.llm_updated_at, '') = ''"
    sql += " ORDER BY COALESCE(m.relevance_score, ga.importance_score) DESC, ga.id DESC LIMIT ?"
    params.append(max(1, min(int(limit or 10), 25)))
    rows = db.execute(sql, params).fetchall()
    if not rows:
        return {"ok": True, "updated": 0, "items": []}
    items = [{
        "id": row["id"],
        "title": row["title"] or "",
        "description": (row["description"] or "")[:700],
        "category": row["category"] or "",
        "source": row["source_name"] or "",
        "country": row["country"] or "",
        "published_at": row["published_at"] or "",
    } for row in rows]
    prompt = {
        "company": _profile_summary(db, org_id),
        "signals": items,
        "instructions": (
            "For each signal return: id, summary (2 sentences, max 320 chars), "
            "category, subcategory, impact_type (one of: regulatory, market, "
            "technology, competitor, customer, partnership, funding, other), "
            "entities (array of up to 5 names), importance (0-100 integer). "
            'Return {"items": [...]}.'
        ),
    }
    data, error, result = _call(db, org_id, settings, SIGNAL_SYSTEM, prompt)
    if error:
        return {"ok": False, "reason": "error", "error": error}
    updated = 0
    now = datetime.utcnow().isoformat()
    for item in (data.get("items") or []):
        try:
            activity_id = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        entities = item.get("entities")
        if isinstance(entities, list):
            entities = ", ".join(str(e) for e in entities[:5])
        elif not isinstance(entities, str):
            entities = ""
        try:
            importance = max(0.0, min(100.0, float(item.get("importance") or 0)))
        except (TypeError, ValueError):
            importance = 0.0
        db.execute(
            """
            UPDATE global_activities SET
                llm_summary = ?, llm_category = ?, llm_subcategory = ?,
                llm_impact_type = ?, llm_entities = ?, llm_importance = ?,
                llm_model = ?, llm_updated_at = ?
            WHERE id = ?
            """,
            (
                str(item.get("summary") or "")[:600],
                str(item.get("category") or "")[:120],
                str(item.get("subcategory") or "")[:120],
                str(item.get("impact_type") or "")[:60],
                entities[:400],
                importance,
                result.model if result else settings.get("model"),
                now,
                activity_id,
            ),
        )
        updated += 1
    db.commit()
    return {"ok": True, "updated": updated, "items": data.get("items") or []}


def analyze_matches(db, org_id, match_ids=None, limit=10):
    settings, reason = _guard(db, org_id)
    if reason:
        return {"ok": False, "reason": reason}
    params = [org_id]
    sql = (
        "SELECT m.id, m.relevance_score, m.relevance_level, m.match_reason, "
        "m.matched_keywords, m.impact_type, ga.title, ga.description, ga.category, "
        "ga.source_name, ga.source_url, ga.published_at, "
        "COALESCE(NULLIF(ga.llm_summary, ''), ga.description) AS summary "
        "FROM organization_activity_matches m "
        "JOIN global_activities ga ON ga.id = m.activity_id "
        "WHERE m.org_id = ? AND ga.status = 'active' "
        "AND COALESCE(m.dismissed_at, '') = ''"
    )
    if match_ids:
        placeholders = ",".join(["?"] * len(match_ids))
        sql += " AND m.id IN (%s)" % placeholders
        params.extend(int(i) for i in match_ids)
    else:
        sql += " AND COALESCE(m.llm_updated_at, '') = ''"
    sql += " ORDER BY m.relevance_score DESC, m.id DESC LIMIT ?"
    params.append(max(1, min(int(limit or 10), 25)))
    rows = db.execute(sql, params).fetchall()
    if not rows:
        return {"ok": True, "updated": 0, "items": []}
    prompt = {
        "company": _profile_summary(db, org_id),
        "watch_topics": _keywords(db, org_id),
        "signals": [{
            "id": row["id"],
            "title": row["title"] or "",
            "summary": (row["summary"] or "")[:600],
            "deterministic_relevance": row["relevance_score"] or 0,
            "deterministic_level": row["relevance_level"] or "",
            "impact_type": row["impact_type"] or "",
        } for row in rows],
        "instructions": (
            "For each signal return: id, relevance (0-100 integer), level "
            "(high, medium, low, not_relevant), confidence (0-100 integer), "
            "analysis (2-3 sentences on why it matters to this company), angle "
            "(one concrete content angle, max 200 chars). "
            'Return {"items": [...]}.'
        ),
    }
    data, error, result = _call(db, org_id, settings, ANALYSIS_SYSTEM, prompt)
    if error:
        return {"ok": False, "reason": "error", "error": error}
    updated = 0
    now = datetime.utcnow().isoformat()
    for item in (data.get("items") or []):
        try:
            match_id = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        level = str(item.get("level") or "").lower()
        if level not in ("high", "medium", "low", "not_relevant"):
            level = ""
        try:
            relevance = max(0.0, min(100.0, float(item.get("relevance") or 0)))
            confidence = max(0.0, min(100.0, float(item.get("confidence") or 0)))
        except (TypeError, ValueError):
            relevance = confidence = 0.0
        db.execute(
            """
            UPDATE organization_activity_matches SET
                llm_relevance = ?, llm_level = ?, llm_confidence = ?,
                llm_analysis = ?, llm_angle = ?, llm_model = ?, llm_updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (
                relevance, level, confidence,
                str(item.get("analysis") or "")[:1200],
                str(item.get("angle") or "")[:400],
                result.model if result else settings.get("model"),
                now, match_id, org_id,
            ),
        )
        updated += 1
    db.commit()
    return {"ok": True, "updated": updated, "items": data.get("items") or []}


def generate_brief(db, org_id, start=None, end=None):
    settings, reason = _guard(db, org_id)
    if reason:
        return {"ok": False, "reason": reason}
    end_date = (end or date.today().isoformat())[:10]
    start_date = (start or (date.today() - timedelta(days=13)).isoformat())[:10]
    rows = db.execute(
        """
        SELECT ga.id, ga.title, ga.description, ga.category, ga.source_name,
               ga.published_at, ga.discovered_at, ga.llm_summary, ga.llm_importance,
               m.relevance_score, m.relevance_level, m.llm_analysis
        FROM global_activities ga
        LEFT JOIN organization_activity_matches m
          ON m.activity_id = ga.id AND m.org_id = ?
        WHERE ga.status = 'active'
          AND substr(COALESCE(NULLIF(ga.published_at, ''), ga.discovered_at), 1, 10)
              BETWEEN ? AND ?
        ORDER BY COALESCE(m.relevance_score, ga.llm_importance, ga.importance_score) DESC
        LIMIT 40
        """,
        (org_id, start_date, end_date),
    ).fetchall()
    opportunities = db.execute(
        "SELECT title, description, relevance_score FROM content_opportunities "
        "WHERE org_id = ? AND status = 'open' ORDER BY relevance_score DESC LIMIT 10",
        (org_id,),
    ).fetchall()
    prompt = {
        "company": _profile_summary(db, org_id),
        "watch_topics": _keywords(db, org_id),
        "period": {"start": start_date, "end": end_date},
        "signals": [{
            "title": row["title"] or "",
            "summary": (row["llm_summary"] or row["description"] or "")[:400],
            "category": row["category"] or "",
            "published_at": row["published_at"] or row["discovered_at"] or "",
            "relevance": row["relevance_score"] or row["llm_importance"] or 0,
        } for row in rows],
        "open_opportunities": [dict(row) for row in opportunities],
        "instructions": (
            "Return JSON with: summary (3-5 sentences), trends (array of 3-5 "
            "strings), risks (array), opportunities (array), competitors (array), "
            "recommended_angles (array of 3-5 strings). Ground every point in the "
            "supplied signals."
        ),
    }
    data, error, result = _call(db, org_id, settings, BRIEF_SYSTEM, prompt)
    if error:
        return {"ok": False, "reason": "error", "error": error}
    sections = []
    if data.get("summary"):
        sections.append(str(data["summary"]).strip())
    for key, label in (
        ("trends", "Trends"),
        ("risks", "Risks"),
        ("opportunities", "Opportunities"),
        ("competitors", "Competitor activity"),
        ("recommended_angles", "Recommended angles"),
    ):
        values = data.get(key)
        if isinstance(values, list) and values:
            sections.append("### " + label + "\n" + "\n".join("- " + str(v) for v in values))
        elif isinstance(values, str) and values.strip():
            sections.append("### " + label + "\n" + values.strip())
    content = "\n\n".join(sections).strip()
    if not content:
        record_usage(db, org_id, "intelligence", settings.get("model"), status="empty")
        return {"ok": False, "reason": "error", "error": "Model returned an empty brief"}
    cur = db.execute(
        "INSERT INTO intelligence_briefs "
        "(org_id, period_start, period_end, filters, content, model) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (org_id, start_date, end_date, json.dumps({"source": "on_demand"}), content,
         result.model if result else settings.get("model")),
    )
    db.commit()
    return {
        "ok": True,
        "brief": {
            "id": cur.lastrowid,
            "period_start": start_date,
            "period_end": end_date,
            "content": content,
            "model": result.model if result else settings.get("model"),
            "created_at": datetime.utcnow().isoformat(),
        },
    }


def list_briefs(db, org_id, limit=20):
    rows = db.execute(
        "SELECT * FROM intelligence_briefs WHERE org_id = ? ORDER BY created_at DESC LIMIT ?",
        (org_id, max(1, min(int(limit or 20), 100))),
    ).fetchall()
    return [dict(row) for row in rows]


def suggest_topics(db, org_id, limit=5):
    settings, reason = _guard(db, org_id)
    if reason:
        return {"ok": False, "reason": reason}
    rows = db.execute(
        """
        SELECT ga.title, ga.description, ga.category, ga.source_name,
               m.relevance_score
        FROM global_activities ga
        LEFT JOIN organization_activity_matches m
          ON m.activity_id = ga.id AND m.org_id = ?
        WHERE ga.status = 'active'
        ORDER BY COALESCE(m.relevance_score, ga.importance_score) DESC
        LIMIT 25
        """,
        (org_id,),
    ).fetchall()
    prompt = {
        "company": _profile_summary(db, org_id),
        "existing_topics": _keywords(db, org_id),
        "recent_signals": [{
            "title": row["title"] or "",
            "summary": (row["description"] or "")[:300],
            "category": row["category"] or "",
        } for row in rows],
        "count": max(1, min(int(limit or 5), 10)),
        "instructions": (
            "Return JSON {\"topics\": [{\"topic\", \"category\", \"keywords\", "
            "\"excluded_keywords\", \"priority\" (high|medium|low), \"reason\"}]}. "
            "Suggest topics not already covered, with comma-separated keywords."
        ),
    }
    data, error, result = _call(db, org_id, settings, TOPIC_SYSTEM, prompt)
    if error:
        return {"ok": False, "reason": "error", "error": error}
    topics = data.get("topics")
    if not isinstance(topics, list):
        return {"ok": False, "reason": "error", "error": "Model returned no topics"}
    cleaned = []
    for item in topics:
        if not isinstance(item, dict) or not str(item.get("topic") or "").strip():
            continue
        priority = str(item.get("priority") or "medium").lower()
        if priority not in ("high", "medium", "low"):
            priority = "medium"
        cleaned.append({
            "topic": str(item["topic"]).strip()[:160],
            "category": str(item.get("category") or "").strip()[:80],
            "keywords": str(item.get("keywords") or "").strip()[:300],
            "excluded_keywords": str(item.get("excluded_keywords") or "").strip()[:300],
            "priority": priority,
            "reason": str(item.get("reason") or "").strip()[:300],
        })
    return {"ok": True, "topics": cleaned, "model": result.model if result else ""}


def synthesize_opportunities(db, org_id, opportunity_ids=None, limit=10):
    settings, reason = _guard(db, org_id)
    if reason:
        return {"ok": False, "reason": reason}
    params = [org_id]
    sql = (
        "SELECT id, title, description, source_type, relevance_score, pillar "
        "FROM content_opportunities WHERE org_id = ? AND status = 'open'"
    )
    if opportunity_ids:
        placeholders = ",".join(["?"] * len(opportunity_ids))
        sql += " AND id IN (%s)" % placeholders
        params.extend(int(i) for i in opportunity_ids)
    else:
        sql += " AND COALESCE(llm_updated_at, '') = ''"
    sql += " ORDER BY relevance_score DESC, id DESC LIMIT ?"
    params.append(max(1, min(int(limit or 10), 25)))
    rows = db.execute(sql, params).fetchall()
    if not rows:
        return {"ok": True, "updated": 0, "items": []}
    prompt = {
        "company": _profile_summary(db, org_id),
        "watch_topics": _keywords(db, org_id),
        "opportunities": [{
            "id": row["id"],
            "title": row["title"] or "",
            "description": (row["description"] or "")[:400],
            "pillar": row["pillar"] or "",
        } for row in rows],
        "instructions": (
            "For each opportunity return: id, title (sharpened, max 140), "
            "description (2-3 sentences), priority (high|medium|low), pillar. "
            'Return {"items": [...]}.'
        ),
    }
    data, error, result = _call(db, org_id, settings, OPPORTUNITY_SYSTEM, prompt)
    if error:
        return {"ok": False, "reason": "error", "error": error}
    updated = 0
    now = datetime.utcnow().isoformat()
    for item in (data.get("items") or []):
        try:
            opp_id = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        priority = str(item.get("priority") or "").lower()
        if priority not in ("high", "medium", "low"):
            priority = ""
        db.execute(
            """
            UPDATE content_opportunities SET
                llm_description = ?, llm_priority = ?, llm_pillar = ?,
                llm_model = ?, llm_updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (
                str(item.get("description") or "")[:1200],
                priority,
                str(item.get("pillar") or "")[:120],
                result.model if result else settings.get("model"),
                now, opp_id, org_id,
            ),
        )
        if str(item.get("title") or "").strip():
            db.execute(
                "UPDATE content_opportunities SET title = ? WHERE id = ? AND org_id = ?",
                (str(item["title"]).strip()[:200], opp_id, org_id),
            )
        updated += 1
    db.commit()
    return {"ok": True, "updated": updated, "items": data.get("items") or []}
