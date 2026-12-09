"""Load company activities relevant to a target date."""


def load_activities(db, org_id, task_date):
    """Return company activities valid on task_date (date-aware retrieval)."""
    rows = db.execute(
        """
        SELECT * FROM company_activities
        WHERE org_id = ?
          AND status IN ('upcoming', 'active')
          AND (start_date IS NULL OR start_date = '' OR start_date <= ?)
          AND (end_date IS NULL OR end_date = '' OR end_date >= ?)
        ORDER BY priority DESC, created_at DESC
        """,
        (org_id, task_date, task_date),
    ).fetchall()
    return [dict(r) for r in rows]
