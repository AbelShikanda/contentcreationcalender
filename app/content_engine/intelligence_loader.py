"""Load relevant worldwide developments for an organization."""


def load_relevant_developments(db, org_id, limit=10):
    """Return accepted/reviewed high/medium relevance matches for the org."""
    rows = db.execute(
        """
        SELECT m.relevance_score, m.relevance_level, m.match_reason, m.matched_keywords,
               m.impact_type, m.review_status,
               ga.title, ga.description, ga.category, ga.source_name, ga.source_url,
               ga.published_at, ga.discovered_at
        FROM organization_activity_matches m
        JOIN global_activities ga ON ga.id = m.activity_id
        WHERE m.org_id = ? AND ga.status = 'active'
          AND m.relevance_level IN ('high', 'medium')
          AND m.review_status IN ('accepted', 'reviewed')
        ORDER BY m.relevance_score DESC, ga.published_at DESC
        LIMIT ?
        """,
        (org_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def load_all_matches(db, org_id, limit=50):
    rows = db.execute(
        """
        SELECT m.relevance_score, m.relevance_level, m.match_reason,
               ga.title, ga.description, ga.category, ga.source_name, ga.published_at
        FROM organization_activity_matches m
        JOIN global_activities ga ON ga.id = m.activity_id
        WHERE m.org_id = ? AND ga.status = 'active'
        ORDER BY m.relevance_score DESC, ga.published_at DESC
        LIMIT ?
        """,
        (org_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]
