"""History checker: avoids repeating ideas and content."""


def get_previous_content(db, org_id, platform_id, limit=5):
    rows = db.execute(
        """
        SELECT dt.content, dt.task_date, p.name AS platform_name
        FROM daily_tasks dt
        JOIN platforms p ON p.id = dt.platform_id
        WHERE dt.org_id = ? AND dt.platform_id = ? AND dt.deleted = 0
          AND dt.content IS NOT NULL AND dt.content <> ''
        ORDER BY dt.task_date DESC
        LIMIT ?
        """,
        (org_id, platform_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def get_recent_titles(db, org_id, limit=10):
    rows = db.execute(
        "SELECT title FROM content_ideas WHERE org_id = ? ORDER BY created_at DESC LIMIT ?",
        (org_id, limit),
    ).fetchall()
    return [r["title"] for r in rows]


def is_idea_recently_used(db, org_id, idea_id, days=30):
    from datetime import date, timedelta
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    row = db.execute(
        "SELECT COUNT(*) AS c FROM content_idea_usage WHERE org_id = ? AND idea_id = ? AND used_at >= ?",
        (org_id, idea_id, cutoff),
    ).fetchone()
    return (row["c"] if row else 0) > 0
