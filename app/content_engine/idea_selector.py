"""Idea selection with priority ordering and usage-history checking."""


def select_idea(db, org_id, preference="balanced"):
    """Select a content idea using the defined priority.

    Priority:
      1. Approved campaign / time-sensitive idea
      2. High-relevance accepted development (via opportunities)
      3. Active company project
      4. Existing approved content idea
      5. Weekly plan core idea
      6. Evergreen fallback
    """
    # 1. Approved campaign ideas
    row = db.execute(
        "SELECT id, title, pillar, notes FROM content_ideas WHERE org_id = ? AND status = 'approved' ORDER BY created_at DESC LIMIT 1",
        (org_id,),
    ).fetchone()
    if row:
        return {"source": "campaign", "id": row["id"], "title": row["title"], "pillar": row["pillar"] or "", "notes": row["notes"] or ""}

    # 2. Idea converted from a high-relevance opportunity
    row = db.execute(
        """
        SELECT ci.id, ci.title, ci.pillar, ci.notes
        FROM content_ideas ci
        JOIN content_opportunities co ON co.content_idea_id = ci.id
        WHERE ci.org_id = ? AND co.status = 'open'
        ORDER BY co.relevance_score DESC LIMIT 1
        """,
        (org_id,),
    ).fetchone()
    if row:
        return {"source": "global_development", "id": row["id"], "title": row["title"], "pillar": row["pillar"] or "", "notes": row["notes"] or ""}

    # 3. Existing non-reused idea
    used = db.execute("SELECT idea_id FROM content_idea_usage WHERE org_id = ?", (org_id,)).fetchall()
    used_ids = [u["idea_id"] for u in used]
    if used_ids:
        placeholders = ",".join(["?"] * len(used_ids))
        row = db.execute(
            f"SELECT id, title, pillar, notes FROM content_ideas WHERE org_id = ? AND id NOT IN ({placeholders}) AND status = 'idea' ORDER BY created_at DESC LIMIT 1",
            [org_id] + used_ids,
        ).fetchone()
    else:
        row = db.execute(
            "SELECT id, title, pillar, notes FROM content_ideas WHERE org_id = ? AND status = 'idea' ORDER BY created_at DESC LIMIT 1",
            (org_id,),
        ).fetchone()
    if row:
        return {"source": "existing_idea", "id": row["id"], "title": row["title"], "pillar": row["pillar"] or "", "notes": row["notes"] or ""}

    # 4. Weekly plan core idea for today
    dow = date_today().strftime("%a")
    wp = db.execute("SELECT core_idea FROM weekly_plan WHERE org_id = ? AND day_of_week = ?", (org_id, dow)).fetchone()
    if wp and wp["core_idea"]:
        return {"source": "weekly_plan", "id": None, "title": wp["core_idea"], "pillar": "", "notes": ""}

    # 5. Evergreen fallback
    return {"source": "evergreen", "id": None, "title": "Industry insight", "pillar": "", "notes": ""}


def record_usage(db, org_id, idea_id, task_date, platform_id):
    db.execute(
        "INSERT INTO content_idea_usage (org_id, idea_id, task_date, platform_id, used_at) VALUES (?, ?, ?, ?, ?)",
        (org_id, idea_id, task_date, platform_id, datetime_utcnow().isoformat()),
    )
    db.commit()


def date_today():
    from datetime import date
    return date.today()


def datetime_utcnow():
    from datetime import datetime
    return datetime.utcnow()
