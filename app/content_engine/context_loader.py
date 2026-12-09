"""Load structured company context for content generation."""

from datetime import date, datetime


def _get(db, query, params=()):
    row = db.execute(query, params).fetchone()
    return dict(row) if row else {}


def load_organization(db, org_id):
    return _get(db, "SELECT * FROM organizations WHERE id = ?", (org_id,))


def load_profile(db, org_id):
    return _get(db, "SELECT * FROM company_profiles WHERE org_id = ?", (org_id,))


def load_pillars(db, org_id):
    rows = db.execute(
        "SELECT name, description, pillar_type FROM company_content_pillars WHERE org_id = ? AND active = 1 ORDER BY pillar_type DESC, sort_order",
        (org_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def load_active_context(db, org_id, target_date=None):
    """Return company context records valid on target_date (defaults to today)."""
    if target_date is None:
        target_date = date.today().isoformat()
    rows = db.execute(
        """
        SELECT * FROM company_context
        WHERE org_id = ? AND status = 'active'
          AND (start_date IS NULL OR start_date = '' OR start_date <= ?)
          AND (end_date IS NULL OR end_date = '' OR end_date >= ?)
        ORDER BY priority DESC, created_at DESC
        """,
        (org_id, target_date, target_date),
    ).fetchall()
    return [dict(r) for r in rows]


def load_generation_settings(db, org_id):
    row = _get(db, "SELECT * FROM generation_settings WHERE org_id = ?", (org_id,))
    if not row:
        return {
            "generation_preference": "balanced",
            "prioritize_global": 1,
            "auto_generate": 0,
            "max_generations_per_day": 10,
        }
    return row


def build_context(org_id, task_date, db):
    """Assemble the structured generation context."""
    org = load_organization(db, org_id)
    profile = load_profile(db, org_id)
    pillars = load_pillars(db, org_id)
    context = load_active_context(db, org_id, task_date)
    settings = load_generation_settings(db, org_id)
    return {
        "organization": org or {},
        "brand_profile": profile or {},
        "content_pillars": pillars,
        "company_context": context,
        "generation_settings": settings,
        "generation_date": task_date,
    }
