"""Content generation service: orchestrates context loading, idea selection,
platform building, quality checks, and history persistence."""


from datetime import datetime
from . import context_loader, activity_loader, intelligence_loader, idea_selector, history_checker, platform_builders, quality_checker


def generate_content(db, org_id, task_id, task_date, platform_id, platform_name, preference="balanced", idea_override=None, idea_id=None):
    """Generate platform-specific content for a task.

    Returns dict:
      { ok, content (structured fields), warnings, context_snapshot, version }
    Does NOT save to the daily task (only to generation history).
    """
    # Load company context
    ctx = context_loader.build_context(org_id, task_date, db)

    # Load date-valid company activities
    activities = activity_loader.load_activities(db, org_id, task_date)
    ctx["active_company_activities"] = activities

    # Load relevant worldwide developments
    developments = intelligence_loader.load_relevant_developments(db, org_id)
    ctx["relevant_global_developments"] = developments

    # Load weekly plan for theme
    wp = db.execute(
        "SELECT core_idea FROM weekly_plan WHERE org_id = ? AND day_of_week = ?",
        (org_id, task_date and __import__("datetime").date.fromisoformat(task_date).strftime("%a")),
    ).fetchone()
    ctx["weekly_theme"] = {"core_idea": wp["core_idea"] if wp else ""}

    # Load content ideas / strategy
    ideas = db.execute(
        "SELECT id, title, pillar, status, notes FROM content_ideas WHERE org_id = ? ORDER BY created_at DESC LIMIT 20",
        (org_id,),
    ).fetchall()
    ctx["content_ideas"] = [dict(r) for r in ideas]

    # Previous content for repetition check
    previous = history_checker.get_previous_content(db, org_id, platform_id)
    ctx["previous_content"] = previous

    task_idea = None
    task_platform = None
    if idea_id:
        task_idea_row = db.execute(
            "SELECT * FROM content_ideas WHERE id = ? AND org_id = ?", (idea_id, org_id)
        ).fetchone()
        task_idea = dict(task_idea_row) if task_idea_row else None
        platform_row = db.execute(
            "SELECT id, name, format, frequency, best_time, tier, active "
            "FROM platforms WHERE id = ? AND org_id = ?",
            (platform_id, org_id),
        ).fetchone()
        task_platform = dict(platform_row) if platform_row else None

    if task_idea and task_platform and not idea_override:
        # Use the task's linked idea and the shared grounded package builder.
        from . import idea_package
        piece = idea_package.generate_piece(
            db, org_id, task_idea["id"], platform_id,
            variant=int(datetime.utcnow().timestamp() * 1000) % 1000000000,
        )
        if piece:
            selected = {
                "source": "idea #" + str(task_idea["id"]),
                "id": task_idea["id"],
                "title": task_idea.get("title") or "",
                "pillar": task_idea.get("pillar") or "",
                "notes": task_idea.get("notes") or "",
            }
            ctx["selected_idea"] = selected
            ctx["task_idea_id"] = task_idea["id"]
            ctx["knowledge_sources"] = piece.get("knowledge_used", [])
            warnings = piece.get("warnings", [])
            content = {
                "title": piece.get("content_title", ""),
                "main_content": piece.get("content", ""),
                "content_angle": piece.get("angle", ""),
                "content_pillar": selected.get("pillar", ""),
                "hook": piece.get("hook", ""),
                "caption": piece.get("caption", ""),
                "script": piece.get("script", ""),
                "cta": piece.get("cta", ""),
                "hashtags": piece.get("hashtags", ""),
                "media_concept": piece.get("media_concept", ""),
                "carousel_outline": piece.get("media_concept", ""),
                "video_scene_suggestions": piece.get("scene_suggestions", ""),
                "source_references": "; ".join(
                    str(k.get("title")) for k in (piece.get("knowledge_used") or []) if k.get("title")
                ) or task_idea.get("source_title", ""),
                "generation_warnings": warnings,
            }
            platform_fields = content
        else:
            task_idea = None

    if not task_idea or idea_override:
        # Select content idea using the original priority logic.
        if idea_override:
            selected = {"source": "accepted_match", "id": None, "title": idea_override, "pillar": "", "notes": ""}
        else:
            selected = idea_selector.select_idea(db, org_id, preference)
        ctx["selected_idea"] = selected

        # Build platform content
        platform_fields = platform_builders.build_platform_content(platform_name, ctx)

        # Quality checks
        profile = ctx.get("brand_profile", {}) or {}
        excluded = [k.strip() for k in (profile.get("keywords_to_avoid") or "").split(",") if k.strip()]
        warnings = quality_checker.check_content(
            platform_name, platform_fields.get("main_content", ""), profile, previous, excluded, task_date
        )

        # Assemble structured result
        content = {
            "title": platform_fields.get("content_title", ""),
            "main_content": platform_fields.get("main_content", ""),
            "content_angle": platform_fields.get("content_angle", ""),
            "content_pillar": selected.get("pillar", ""),
            "hook": platform_fields.get("hook", ""),
            "caption": platform_fields.get("caption", ""),
            "script": platform_fields.get("script", ""),
            "cta": platform_fields.get("cta", ""),
            "hashtags": platform_fields.get("hashtags", ""),
            "media_concept": platform_fields.get("media_concept", ""),
            "carousel_outline": platform_fields.get("media_concept", ""),
            "video_scene_suggestions": platform_fields.get("scene_suggestions") or platform_fields.get("scene_structure", ""),
            "source_references": "; ".join(
                f"{d.get('title')} ({d.get('source_name')})" for d in developments[:3]
            ),
            "generation_warnings": warnings,
        }

    # Save to generation history (version 1 = new draft)
    version = _next_version(db, task_id)
    now = datetime.utcnow().isoformat()
    db.execute(
        """
        INSERT INTO content_generation_history
        (org_id, task_id, task_date, platform_id, generation_version, context_snapshot,
         generated_content, platform_fields, warnings, quality_score, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            org_id, task_id, task_date, platform_id, version,
            _json(ctx), _json(content), _json(platform_fields),
            _json(warnings), _quality_score(warnings), now,
        ),
    )
    db.commit()

    return {
        "ok": True,
        "version": version,
        "content": content,
        "warnings": warnings,
        "idea_source": selected.get("source"),
        "quality_score": _quality_score(warnings),
    }


def _next_version(db, task_id):
    row = db.execute(
        "SELECT COALESCE(MAX(generation_version), 0) AS v FROM content_generation_history WHERE task_id = ?",
        (task_id,),
    ).fetchone()
    return (row["v"] if row else 0) + 1


def _quality_score(warnings):
    base = 100
    base -= len(warnings) * 15
    return max(0, min(100, base))


def _json(obj):
    import json
    return json.dumps(obj, default=str)


def get_generation_history(db, task_id):
    rows = db.execute(
        """
        SELECT * FROM content_generation_history
        WHERE task_id = ?
        ORDER BY generation_version DESC
        """,
        (task_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def restore_generation(db, history_id, task_id):
    """Mark a historical version as the one to use; returns its content."""
    row = db.execute(
        "SELECT * FROM content_generation_history WHERE id = ? AND task_id = ?",
        (history_id, task_id),
    ).fetchone()
    if not row:
        return None
    import json
    return {
        "id": row["id"],
        "version": row["generation_version"],
        "content": json.loads(row["generated_content"] or "{}"),
        "warnings": json.loads(row["warnings"] or "[]"),
        "platform_fields": json.loads(row["platform_fields"] or "{}"),
        "created_at": row["created_at"],
    }
