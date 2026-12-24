import base64
import csv
import io
import os
import sqlite3
import json
import hashlib
import ipaddress
import logging
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import zipfile
from calendar import month_name, monthcalendar
from datetime import date, datetime, timedelta
from flask import Flask, Response, render_template, request, jsonify, redirect, url_for, g, session, send_file, send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.utils import secure_filename

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("CONTENT_DB_PATH") or os.path.join(BASE_DIR, "content.db")
UPLOAD_FOLDER = os.environ.get("CONTENT_UPLOAD_FOLDER") or os.path.join(BASE_DIR, "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def _load_secret_key():
    """Use an explicit env key, else a persisted random local key."""
    env_key = os.environ.get("CONTENT_SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(BASE_DIR, ".secret_key")
    try:
        if os.path.exists(key_path):
            with open(key_path, "r", encoding="utf-8") as f:
                stored = f.read().strip()
            if stored:
                return stored
        key = secrets.token_hex(32)
        with open(key_path, "w", encoding="utf-8") as f:
            f.write(key)
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        return key
    except OSError:
        # Never fall back to a hard-coded key; a random per-process key is safer.
        return secrets.token_hex(32)


app = Flask(__name__)
app.config["SECRET_KEY"] = _load_secret_key()
app.config["DATABASE"] = DB_PATH
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB upload limit
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["JSON_SORT_KEYS"] = False

ALLOWED_EXTENSIONS = {"pdf", "docx", "txt", "csv", "xlsx", "md"}

# Make the app/content_engine package importable from app.py (app.py and app/ dir coexist)
import sys as _sys
_CONTENT_ENGINE_PATH = os.path.join(BASE_DIR, "app")
if _CONTENT_ENGINE_PATH not in _sys.path:
    _sys.path.insert(0, _CONTENT_ENGINE_PATH)
from content_engine import (  # noqa: E402
    generate_content,
    get_generation_history,
    restore_generation,
    generate_package,
    insert_package,
    generate_piece,
)
from content_engine.llm_config import (  # noqa: E402
    PROVIDER_DEFAULTS,
    configure as configure_llm,
    decrypt_api_key,
    default_base_url,
    encrypt_api_key,
    is_ready,
    load_llm_settings,
    mask_api_key,
    provider_shape,
)
from content_engine.llm_provider import (  # noqa: E402
    LLMError,
    test_connection,
)
from content_engine import llm_writer  # noqa: E402
from content_engine import intelligence_ai  # noqa: E402
from performance import (  # noqa: E402
    ACTION_FIELDS,
    METRIC_FIELDS,
    MetaError,
    build_performance_snapshot,
    compute_targets,
    derive_metrics,
    fetch_ad_insights,
    fetch_ad_status,
    fetch_placement_insights,
    format_money,
    format_number,
    format_pct,
    normalize_account_id,
    serialize_boost_profile,
    serialize_image,
    svg_bar_chart,
    svg_hbar_chart,
    svg_line_chart,
    test_connection as meta_test_connection,
)
from performance.exports import build_report_workbook, image_data_uri  # noqa: E402

configure_llm(app.config["SECRET_KEY"])


def get_db():
    db = getattr(g, "_database", None)
    if db is None:
        db = g._database = sqlite3.connect(DB_PATH, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA busy_timeout = 5000")
        try:
            db.execute("PRAGMA journal_mode = WAL")
        except sqlite3.DatabaseError:
            pass
    return db


@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, "_database", None)
    if db is not None:
        db.close()


_DB_INITIALIZED = False


def init_db():
    global _DB_INITIALIZED
    if _DB_INITIALIZED:
        return
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS organizations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            slug TEXT NOT NULL UNIQUE,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS platforms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            format TEXT,
            frequency TEXT DEFAULT 'Daily',
            best_time TEXT,
            tier TEXT DEFAULT 'Tier 1',
            active INTEGER DEFAULT 1,
            default_content TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );
        CREATE TABLE IF NOT EXISTS daily_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            task_date TEXT,
            platform_id INTEGER NOT NULL,
            idea_id INTEGER,
            status TEXT DEFAULT 'pending',
            title TEXT DEFAULT '',
            content TEXT DEFAULT '',
            link TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            deleted INTEGER DEFAULT 0,
            content_group TEXT DEFAULT '',
            UNIQUE(org_id, task_date, platform_id),
            FOREIGN KEY (org_id) REFERENCES organizations(id),
            FOREIGN KEY (platform_id) REFERENCES platforms(id)
        );
        CREATE TABLE IF NOT EXISTS content_ideas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            concept TEXT DEFAULT '',
            content_angle TEXT DEFAULT '',
            objective TEXT DEFAULT '',
            pillar TEXT,
            status TEXT DEFAULT 'idea',
            priority TEXT DEFAULT 'medium',
            platform_id INTEGER,
            format TEXT DEFAULT '',
            target_audience TEXT DEFAULT '',
            campaign TEXT DEFAULT '',
            tags TEXT DEFAULT '',
            target_date TEXT DEFAULT '',
            source_kind TEXT DEFAULT 'manual',
            source_id INTEGER,
            source_title TEXT DEFAULT '',
            source_name TEXT DEFAULT '',
            source_url TEXT DEFAULT '',
            intelligence_match_id INTEGER,
            converted_task_id INTEGER,
            review_notes TEXT DEFAULT '',
            approved_at TEXT DEFAULT '',
            source_date TEXT,
            published_date TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT '',
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );
        CREATE TABLE IF NOT EXISTS weekly_plan (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            day_of_week TEXT NOT NULL,
            core_idea TEXT,
            tier1_outputs TEXT,
            tier2_outputs TEXT,
            status TEXT DEFAULT 'pending',
            notes TEXT DEFAULT '',
            UNIQUE(org_id, day_of_week),
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );
        """
    )
    # Migrations for existing DBs
    for tbl, col in [
        ("platforms", "org_id"),
        ("daily_tasks", "org_id"),
        ("content_ideas", "org_id"),
        ("weekly_plan", "org_id"),
        ("platforms", "default_content"),
        ("daily_tasks", "content"),
        ("daily_tasks", "title"),
        ("daily_tasks", "best_time"),
        ("daily_tasks", "content_group"),
    ]:
        try:
            db.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} TEXT DEFAULT ''")
        except sqlite3.OperationalError:
            pass
    try:
        db.execute("ALTER TABLE daily_tasks ADD COLUMN deleted INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass

    # Unscheduled backlog tasks need a NULL task_date. SQLite cannot drop the
    # NOT NULL constraint in place, so rebuild the table once when upgrading.
    task_date_info = next(
        (row for row in db.execute("PRAGMA table_info(daily_tasks)") if row["name"] == "task_date"),
        None,
    )
    if task_date_info and task_date_info["notnull"]:
        db.execute("PRAGMA foreign_keys = OFF")
        db.executescript(
            """
            BEGIN;
            CREATE TABLE daily_tasks_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                task_date TEXT,
                platform_id INTEGER NOT NULL,
                status TEXT DEFAULT 'pending',
                content TEXT DEFAULT '',
                link TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                best_time TEXT DEFAULT '',
                deleted INTEGER DEFAULT 0,
                title TEXT DEFAULT '',
                content_group TEXT DEFAULT '',
                UNIQUE(org_id, task_date, platform_id),
                FOREIGN KEY (org_id) REFERENCES organizations(id),
                FOREIGN KEY (platform_id) REFERENCES platforms(id)
            );
            INSERT INTO daily_tasks_new (
                id, org_id, task_date, platform_id, status, content, link, notes,
                created_at, best_time, deleted, title
            )
            SELECT id, org_id, task_date, platform_id, status, content, link, notes,
                   created_at, best_time, deleted, title
            FROM daily_tasks;
            DROP TABLE daily_tasks;
            ALTER TABLE daily_tasks_new RENAME TO daily_tasks;
            COMMIT;
            """
        )
        db.execute("PRAGMA foreign_keys = ON")

    # Backward-compatible columns for the Intelligence + Ideas workspaces.
    def add_column(table, column, decl):
        existing = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            try:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
            except sqlite3.OperationalError:
                # The table may not exist yet on a fresh database; it is created
                # with the full schema by a later migration pass.
                pass

    for table, column, decl in [
        ("daily_tasks", "idea_id", "INTEGER"),
        ("content_ideas", "description", "TEXT DEFAULT ''"),
        ("content_ideas", "concept", "TEXT DEFAULT ''"),
        ("content_ideas", "content_angle", "TEXT DEFAULT ''"),
        ("content_ideas", "objective", "TEXT DEFAULT ''"),
        ("content_ideas", "priority", "TEXT DEFAULT 'medium'"),
        ("content_ideas", "platform_id", "INTEGER"),
        ("content_ideas", "format", "TEXT DEFAULT ''"),
        ("content_ideas", "target_audience", "TEXT DEFAULT ''"),
        ("content_ideas", "campaign", "TEXT DEFAULT ''"),
        ("content_ideas", "tags", "TEXT DEFAULT ''"),
        ("content_ideas", "target_date", "TEXT DEFAULT ''"),
        ("content_ideas", "source_kind", "TEXT DEFAULT 'manual'"),
        ("content_ideas", "source_id", "INTEGER"),
        ("content_ideas", "source_title", "TEXT DEFAULT ''"),
        ("content_ideas", "source_name", "TEXT DEFAULT ''"),
        ("content_ideas", "source_url", "TEXT DEFAULT ''"),
        ("content_ideas", "intelligence_match_id", "INTEGER"),
        ("content_ideas", "converted_task_id", "INTEGER"),
        ("content_ideas", "review_notes", "TEXT DEFAULT ''"),
        ("content_ideas", "approved_at", "TEXT DEFAULT ''"),
        ("content_ideas", "updated_at", "TEXT DEFAULT ''"),
        ("organization_activity_matches", "saved_at", "TEXT DEFAULT ''"),
        ("organization_activity_matches", "dismissed_at", "TEXT DEFAULT ''"),
        ("organization_activity_matches", "reviewed_at", "TEXT DEFAULT ''"),
        ("organization_activity_matches", "content_idea_id", "INTEGER"),
        ("content_idea_usage", "task_id", "INTEGER"),
        ("company_profiles", "operating_region", "TEXT DEFAULT ''"),
        ("company_profiles", "contact_email", "TEXT DEFAULT ''"),
        ("company_profiles", "contact_phone", "TEXT DEFAULT ''"),
        ("company_profiles", "brand_primary_color", "TEXT DEFAULT ''"),
        ("company_profiles", "brand_secondary_color", "TEXT DEFAULT ''"),
        ("company_profiles", "brand_accent_color", "TEXT DEFAULT ''"),
        ("company_profiles", "preferred_terminology", "TEXT DEFAULT ''"),
        ("company_profiles", "brand_guidelines", "TEXT DEFAULT ''"),
        ("company_profiles", "brand_logo_url", "TEXT DEFAULT ''"),
        ("company_documents", "title", "TEXT DEFAULT ''"),
        ("company_documents", "description", "TEXT DEFAULT ''"),
        ("company_documents", "category", "TEXT DEFAULT 'Custom Knowledge'"),
        ("company_documents", "tags", "TEXT DEFAULT ''"),
        ("company_documents", "source_name", "TEXT DEFAULT ''"),
        ("company_documents", "source_url", "TEXT DEFAULT ''"),
        # LLM configuration (API key stored encrypted).
        ("generation_settings", "llm_enabled", "INTEGER DEFAULT 0"),
        ("generation_settings", "llm_provider", "TEXT DEFAULT 'openai'"),
        ("generation_settings", "llm_base_url", "TEXT DEFAULT ''"),
        ("generation_settings", "llm_model", "TEXT DEFAULT ''"),
        ("generation_settings", "llm_api_key", "TEXT DEFAULT ''"),
        ("generation_settings", "llm_temperature", "REAL DEFAULT 0.7"),
        ("generation_settings", "llm_max_tokens", "INTEGER DEFAULT 1200"),
        ("generation_settings", "llm_use_content", "INTEGER DEFAULT 1"),
        ("generation_settings", "llm_use_ideas", "INTEGER DEFAULT 1"),
        ("generation_settings", "llm_use_intelligence", "INTEGER DEFAULT 1"),
        ("generation_settings", "llm_intel_daily_cap", "INTEGER DEFAULT 20"),
        ("generation_settings", "llm_last_check_at", "TEXT DEFAULT ''"),
        ("generation_settings", "llm_last_check_status", "TEXT DEFAULT ''"),
        # Market-intelligence AI columns.
        ("global_activities", "llm_summary", "TEXT DEFAULT ''"),
        ("global_activities", "llm_category", "TEXT DEFAULT ''"),
        ("global_activities", "llm_subcategory", "TEXT DEFAULT ''"),
        ("global_activities", "llm_impact_type", "TEXT DEFAULT ''"),
        ("global_activities", "llm_entities", "TEXT DEFAULT ''"),
        ("global_activities", "llm_importance", "REAL DEFAULT 0"),
        ("global_activities", "llm_model", "TEXT DEFAULT ''"),
        ("global_activities", "llm_updated_at", "TEXT DEFAULT ''"),
        ("organization_activity_matches", "llm_relevance", "REAL DEFAULT 0"),
        ("organization_activity_matches", "llm_level", "TEXT DEFAULT ''"),
        ("organization_activity_matches", "llm_confidence", "REAL DEFAULT 0"),
        ("organization_activity_matches", "llm_analysis", "TEXT DEFAULT ''"),
        ("organization_activity_matches", "llm_angle", "TEXT DEFAULT ''"),
        ("organization_activity_matches", "llm_model", "TEXT DEFAULT ''"),
        ("organization_activity_matches", "llm_updated_at", "TEXT DEFAULT ''"),
        ("content_opportunities", "llm_description", "TEXT DEFAULT ''"),
        ("content_opportunities", "llm_priority", "TEXT DEFAULT ''"),
        ("content_opportunities", "llm_pillar", "TEXT DEFAULT ''"),
        ("content_opportunities", "llm_model", "TEXT DEFAULT ''"),
        ("content_opportunities", "llm_updated_at", "TEXT DEFAULT ''"),
    ]:
        add_column(table, column, decl)
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_content_ideas_intel_match "
        "ON content_ideas(org_id, intelligence_match_id) "
        "WHERE intelligence_match_id IS NOT NULL"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_daily_tasks_idea ON daily_tasks(idea_id)"
    )
    db.commit()

    # Phase 1: Company intelligence database foundation (backward-compatible)
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS company_profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL UNIQUE,
            company_name TEXT,
            company_description TEXT,
            industry TEXT,
            sub_industry TEXT,
            country TEXT,
            city TEXT,
            website TEXT,
            products TEXT,
            services TEXT,
            target_audience TEXT,
            customer_demographics TEXT,
            unique_selling_points TEXT,
            brand_positioning TEXT,
            brand_voice TEXT,
            communication_style TEXT,
            marketing_objectives TEXT,
            business_objectives TEXT,
            competitors TEXT,
            industry_keywords TEXT,
            keywords_to_avoid TEXT,
            preferred_language TEXT DEFAULT 'en',
            operating_region TEXT DEFAULT '',
            contact_email TEXT DEFAULT '',
            contact_phone TEXT DEFAULT '',
            brand_primary_color TEXT DEFAULT '',
            brand_secondary_color TEXT DEFAULT '',
            brand_accent_color TEXT DEFAULT '',
            preferred_terminology TEXT DEFAULT '',
            brand_guidelines TEXT DEFAULT '',
            brand_logo_url TEXT DEFAULT '',
            notes TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );
        CREATE INDEX IF NOT EXISTS idx_company_profiles_org ON company_profiles(org_id);

        CREATE TABLE IF NOT EXISTS company_context (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            category TEXT,
            start_date TEXT,
            end_date TEXT,
            status TEXT DEFAULT 'active',
            priority TEXT DEFAULT 'medium',
            source TEXT,
            notes TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );
        CREATE INDEX IF NOT EXISTS idx_company_context_org ON company_context(org_id);
        CREATE INDEX IF NOT EXISTS idx_company_context_org_date ON company_context(org_id, start_date, end_date);

        CREATE TABLE IF NOT EXISTS company_social_profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            platform TEXT NOT NULL,
            url TEXT NOT NULL,
            last_checked TEXT,
            http_status INTEGER,
            verification_status TEXT DEFAULT 'unchecked',
            retrieved_title TEXT,
            retrieved_description TEXT,
            retrieved_content TEXT,
            last_successful_retrieval TEXT,
            retrieval_error TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );
        CREATE INDEX IF NOT EXISTS idx_company_social_profiles_org ON company_social_profiles(org_id);

        CREATE TABLE IF NOT EXISTS company_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            filename TEXT NOT NULL,
            original_filename TEXT NOT NULL,
            file_path TEXT NOT NULL,
            file_type TEXT,
            file_size INTEGER,
            extracted_text TEXT,
            extraction_status TEXT DEFAULT 'pending',
            extraction_error TEXT,
            title TEXT DEFAULT '',
            description TEXT DEFAULT '',
            category TEXT DEFAULT 'Custom Knowledge',
            tags TEXT DEFAULT '',
            source_name TEXT DEFAULT '',
            source_url TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );
        CREATE INDEX IF NOT EXISTS idx_company_documents_org ON company_documents(org_id);

        CREATE TABLE IF NOT EXISTS company_content_pillars (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            description TEXT,
            pillar_type TEXT DEFAULT 'primary',
            active INTEGER DEFAULT 1,
            sort_order INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );
        CREATE INDEX IF NOT EXISTS idx_company_content_pillars_org ON company_content_pillars(org_id);

        CREATE TABLE IF NOT EXISTS company_activities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            activity_type TEXT,
            start_date TEXT,
            end_date TEXT,
            priority TEXT DEFAULT 'medium',
            status TEXT DEFAULT 'upcoming',
            source TEXT,
            verification_status TEXT DEFAULT 'unverified',
            content_relevance TEXT,
            shareable INTEGER DEFAULT 0,
            requires_approval INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );
        CREATE INDEX IF NOT EXISTS idx_company_activities_org ON company_activities(org_id);
        CREATE INDEX IF NOT EXISTS idx_company_activities_org_date ON company_activities(org_id, start_date, end_date);

        CREATE TABLE IF NOT EXISTS global_activities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT,
            category TEXT,
            subcategory TEXT,
            source_name TEXT,
            source_url TEXT,
            country TEXT,
            region TEXT,
            published_at TEXT,
            discovered_at TEXT DEFAULT CURRENT_TIMESTAMP,
            event_date TEXT,
            importance_score REAL DEFAULT 0,
            verification_status TEXT DEFAULT 'unverified',
            content_hash TEXT,
            language TEXT DEFAULT 'en',
            status TEXT DEFAULT 'active',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_global_activities_category ON global_activities(category);
        CREATE INDEX IF NOT EXISTS idx_global_activities_published ON global_activities(published_at);
        CREATE INDEX IF NOT EXISTS idx_global_activities_hash ON global_activities(content_hash);
        CREATE INDEX IF NOT EXISTS idx_global_activities_source_url ON global_activities(source_url);

        CREATE TABLE IF NOT EXISTS activity_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            source_type TEXT NOT NULL,
            url TEXT,
            active INTEGER DEFAULT 1,
            last_collected TEXT,
            last_successful TEXT,
            error_count INTEGER DEFAULT 0,
            last_error TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS company_watch_topics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            topic TEXT NOT NULL,
            category TEXT,
            keywords TEXT,
            excluded_keywords TEXT,
            geographic_scope TEXT DEFAULT 'global',
            priority TEXT DEFAULT 'medium',
            active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );
        CREATE INDEX IF NOT EXISTS idx_company_watch_topics_org ON company_watch_topics(org_id);

        CREATE TABLE IF NOT EXISTS organization_activity_matches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            activity_id INTEGER NOT NULL,
            relevance_score REAL DEFAULT 0,
            relevance_level TEXT DEFAULT 'not_relevant',
            match_reason TEXT,
            matched_keywords TEXT,
            impact_type TEXT DEFAULT 'general_information',
            review_status TEXT DEFAULT 'pending',
            content_opportunity INTEGER DEFAULT 0,
            saved_at TEXT DEFAULT '',
            dismissed_at TEXT DEFAULT '',
            reviewed_at TEXT DEFAULT '',
            content_idea_id INTEGER,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(org_id, activity_id),
            FOREIGN KEY (org_id) REFERENCES organizations(id),
            FOREIGN KEY (activity_id) REFERENCES global_activities(id)
        );
        CREATE INDEX IF NOT EXISTS idx_org_activity_matches_org ON organization_activity_matches(org_id);
        CREATE INDEX IF NOT EXISTS idx_org_activity_matches_activity ON organization_activity_matches(activity_id);
        CREATE INDEX IF NOT EXISTS idx_org_activity_matches_score ON organization_activity_matches(org_id, relevance_score);

        CREATE TABLE IF NOT EXISTS content_generation_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            task_id INTEGER,
            task_date TEXT,
            platform_id INTEGER,
            generation_version INTEGER DEFAULT 1,
            context_snapshot TEXT,
            generated_content TEXT,
            platform_fields TEXT,
            warnings TEXT,
            quality_score REAL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id),
            FOREIGN KEY (task_id) REFERENCES daily_tasks(id)
        );
        CREATE INDEX IF NOT EXISTS idx_content_generation_history_task ON content_generation_history(task_id);
        CREATE INDEX IF NOT EXISTS idx_content_generation_history_org ON content_generation_history(org_id);

        CREATE TABLE IF NOT EXISTS content_opportunities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            source_type TEXT,
            source_id INTEGER,
            relevance_score REAL DEFAULT 0,
            status TEXT DEFAULT 'open',
            content_idea_id INTEGER,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id),
            FOREIGN KEY (content_idea_id) REFERENCES content_ideas(id)
        );
        CREATE INDEX IF NOT EXISTS idx_content_opportunities_org ON content_opportunities(org_id);

        CREATE TABLE IF NOT EXISTS content_idea_usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            idea_id INTEGER NOT NULL,
            task_id INTEGER,
            task_date TEXT,
            platform_id INTEGER,
            used_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id),
            FOREIGN KEY (idea_id) REFERENCES content_ideas(id)
        );
        CREATE INDEX IF NOT EXISTS idx_content_idea_usage_org ON content_idea_usage(org_id);
        CREATE INDEX IF NOT EXISTS idx_content_idea_usage_idea ON content_idea_usage(idea_id);

        CREATE TABLE IF NOT EXISTS generation_settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL UNIQUE,
            generation_preference TEXT DEFAULT 'balanced',
            prioritize_global INTEGER DEFAULT 1,
            auto_generate INTEGER DEFAULT 0,
            max_generations_per_day INTEGER DEFAULT 10,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );

        CREATE TABLE IF NOT EXISTS collection_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_name TEXT NOT NULL,
            status TEXT DEFAULT 'idle',
            last_run TEXT,
            last_successful TEXT,
            error_message TEXT,
            run_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS content_knowledge (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            task_id INTEGER,
            idea_id INTEGER,
            platform_id INTEGER,
            title TEXT DEFAULT '',
            platform TEXT DEFAULT '',
            content TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            tags TEXT DEFAULT '',
            metadata TEXT DEFAULT '',
            source TEXT DEFAULT 'approved_content',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_content_knowledge_org_hash
            ON content_knowledge(org_id, content_hash);
        CREATE INDEX IF NOT EXISTS idx_content_knowledge_org ON content_knowledge(org_id);

        CREATE TABLE IF NOT EXISTS llm_usage_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            feature TEXT NOT NULL,
            model TEXT DEFAULT '',
            tokens_in INTEGER DEFAULT 0,
            tokens_out INTEGER DEFAULT 0,
            cost_estimate REAL DEFAULT 0,
            status TEXT DEFAULT 'ok',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );
        CREATE INDEX IF NOT EXISTS idx_llm_usage_log_org_date
            ON llm_usage_log(org_id, feature, created_at);

        CREATE TABLE IF NOT EXISTS intelligence_briefs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            period_start TEXT DEFAULT '',
            period_end TEXT DEFAULT '',
            filters TEXT DEFAULT '',
            content TEXT NOT NULL,
            model TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );
        CREATE INDEX IF NOT EXISTS idx_intelligence_briefs_org
            ON intelligence_briefs(org_id, created_at);

        CREATE TABLE IF NOT EXISTS performance_integrations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            provider TEXT NOT NULL DEFAULT 'meta',
            account_id TEXT DEFAULT '',
            account_name TEXT DEFAULT '',
            currency TEXT DEFAULT '',
            access_token TEXT DEFAULT '',
            token_hint TEXT DEFAULT '',
            last_checked_at TEXT DEFAULT '',
            last_sync_at TEXT DEFAULT '',
            last_error TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT '',
            UNIQUE(org_id, provider),
            FOREIGN KEY (org_id) REFERENCES organizations(id)
        );

        CREATE TABLE IF NOT EXISTS task_boost_profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            task_id INTEGER NOT NULL UNIQUE,
            provider TEXT DEFAULT '',
            external_ad_id TEXT DEFAULT '',
            objective TEXT DEFAULT '',
            start_date TEXT DEFAULT '',
            end_date TEXT DEFAULT '',
            budget REAL,
            currency TEXT DEFAULT '',
            target_metric TEXT DEFAULT '',
            target_value REAL,
            manual_status TEXT DEFAULT '',
            manual_status_set_at TEXT DEFAULT '',
            api_effective_status TEXT DEFAULT '',
            api_status_checked_at TEXT DEFAULT '',
            tracking_ended INTEGER DEFAULT 0,
            last_synced_at TEXT DEFAULT '',
            sync_error TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT '',
            FOREIGN KEY (org_id) REFERENCES organizations(id),
            FOREIGN KEY (task_id) REFERENCES daily_tasks(id)
        );
        CREATE INDEX IF NOT EXISTS idx_task_boost_profiles_org ON task_boost_profiles(org_id);

        CREATE TABLE IF NOT EXISTS task_performance_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            task_id INTEGER NOT NULL,
            recorded_at TEXT DEFAULT CURRENT_TIMESTAMP,
            entry_date TEXT DEFAULT '',
            spend REAL,
            impressions INTEGER,
            reach INTEGER,
            clicks INTEGER,
            link_clicks INTEGER,
            reactions INTEGER,
            comments INTEGER,
            shares INTEGER,
            saves INTEGER,
            video_views INTEGER,
            messages_started INTEGER,
            whatsapp_conversations INTEGER,
            leads INTEGER,
            conversions INTEGER,
            revenue REAL,
            engagements INTEGER DEFAULT 0,
            notes TEXT DEFAULT '',
            source TEXT DEFAULT 'manual',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT '',
            FOREIGN KEY (org_id) REFERENCES organizations(id),
            FOREIGN KEY (task_id) REFERENCES daily_tasks(id)
        );
        CREATE INDEX IF NOT EXISTS idx_task_perf_entries_task ON task_performance_entries(task_id, entry_date);

        CREATE TABLE IF NOT EXISTS task_performance_daily (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            task_id INTEGER NOT NULL,
            provider TEXT DEFAULT 'meta',
            external_ad_id TEXT DEFAULT '',
            metric_date TEXT NOT NULL,
            placement TEXT DEFAULT '',
            spend REAL DEFAULT 0,
            impressions INTEGER DEFAULT 0,
            reach INTEGER DEFAULT 0,
            clicks INTEGER DEFAULT 0,
            link_clicks INTEGER DEFAULT 0,
            reactions INTEGER DEFAULT 0,
            comments INTEGER DEFAULT 0,
            shares INTEGER DEFAULT 0,
            saves INTEGER DEFAULT 0,
            video_views INTEGER DEFAULT 0,
            messages_started INTEGER DEFAULT 0,
            whatsapp_conversations INTEGER DEFAULT 0,
            leads INTEGER DEFAULT 0,
            conversions INTEGER DEFAULT 0,
            revenue REAL DEFAULT 0,
            engagements INTEGER DEFAULT 0,
            currency TEXT DEFAULT '',
            synced_at TEXT DEFAULT '',
            UNIQUE(task_id, provider, external_ad_id, metric_date, placement),
            FOREIGN KEY (org_id) REFERENCES organizations(id),
            FOREIGN KEY (task_id) REFERENCES daily_tasks(id)
        );
        CREATE INDEX IF NOT EXISTS idx_task_perf_daily_task ON task_performance_daily(task_id, metric_date);

        CREATE TABLE IF NOT EXISTS task_performance_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            task_id INTEGER NOT NULL,
            performance_entry_id INTEGER,
            filename TEXT NOT NULL,
            original_filename TEXT NOT NULL,
            file_path TEXT NOT NULL,
            mime_type TEXT DEFAULT '',
            file_size INTEGER DEFAULT 0,
            caption TEXT DEFAULT '',
            include_in_report INTEGER DEFAULT 1,
            uploaded_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (org_id) REFERENCES organizations(id),
            FOREIGN KEY (task_id) REFERENCES daily_tasks(id)
        );
        CREATE INDEX IF NOT EXISTS idx_task_perf_images_task ON task_performance_images(task_id);
        """
    )
    db.commit()

    # Post-creation migration pass: these tables are created above with their
    # legacy columns, so the LLM and intelligence columns are added here for
    # fresh databases (and skipped when an older database already has them).
    for table, column, decl in [
        ("generation_settings", "llm_enabled", "INTEGER DEFAULT 0"),
        ("generation_settings", "llm_provider", "TEXT DEFAULT 'openai'"),
        ("generation_settings", "llm_base_url", "TEXT DEFAULT ''"),
        ("generation_settings", "llm_model", "TEXT DEFAULT ''"),
        ("generation_settings", "llm_api_key", "TEXT DEFAULT ''"),
        ("generation_settings", "llm_temperature", "REAL DEFAULT 0.7"),
        ("generation_settings", "llm_max_tokens", "INTEGER DEFAULT 1200"),
        ("generation_settings", "llm_use_content", "INTEGER DEFAULT 1"),
        ("generation_settings", "llm_use_ideas", "INTEGER DEFAULT 1"),
        ("generation_settings", "llm_use_intelligence", "INTEGER DEFAULT 1"),
        ("generation_settings", "llm_intel_daily_cap", "INTEGER DEFAULT 20"),
        ("generation_settings", "llm_last_check_at", "TEXT DEFAULT ''"),
        ("generation_settings", "llm_last_check_status", "TEXT DEFAULT ''"),
        ("global_activities", "llm_summary", "TEXT DEFAULT ''"),
        ("global_activities", "llm_category", "TEXT DEFAULT ''"),
        ("global_activities", "llm_subcategory", "TEXT DEFAULT ''"),
        ("global_activities", "llm_impact_type", "TEXT DEFAULT ''"),
        ("global_activities", "llm_entities", "TEXT DEFAULT ''"),
        ("global_activities", "llm_importance", "REAL DEFAULT 0"),
        ("global_activities", "llm_model", "TEXT DEFAULT ''"),
        ("global_activities", "llm_updated_at", "TEXT DEFAULT ''"),
        ("organization_activity_matches", "llm_relevance", "REAL DEFAULT 0"),
        ("organization_activity_matches", "llm_level", "TEXT DEFAULT ''"),
        ("organization_activity_matches", "llm_confidence", "REAL DEFAULT 0"),
        ("organization_activity_matches", "llm_analysis", "TEXT DEFAULT ''"),
        ("organization_activity_matches", "llm_angle", "TEXT DEFAULT ''"),
        ("organization_activity_matches", "llm_model", "TEXT DEFAULT ''"),
        ("organization_activity_matches", "llm_updated_at", "TEXT DEFAULT ''"),
        ("content_opportunities", "llm_description", "TEXT DEFAULT ''"),
        ("content_opportunities", "llm_priority", "TEXT DEFAULT ''"),
        ("content_opportunities", "llm_pillar", "TEXT DEFAULT ''"),
        ("content_opportunities", "llm_model", "TEXT DEFAULT ''"),
        ("content_opportunities", "llm_updated_at", "TEXT DEFAULT ''"),
    ]:
        add_column(table, column, decl)
    db.commit()

    # Ensure content_opportunities has pillar column (backward-compatible)
    try:
        db.execute("ALTER TABLE content_opportunities ADD COLUMN pillar TEXT DEFAULT ''")
    except sqlite3.OperationalError:
        pass
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_daily_tasks_org_date ON daily_tasks(org_id, task_date, deleted)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_content_ideas_org_status ON content_ideas(org_id, status)"
    )
    db.commit()
    _DB_INITIALIZED = True


DAYS_OF_WEEK = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
app.jinja_env.globals["DAYS_OF_WEEK"] = DAYS_OF_WEEK
app.jinja_env.filters["numfmt"] = format_number
app.jinja_env.filters["moneyfmt"] = format_money
app.jinja_env.filters["pctfmt"] = format_pct

# Base platform templates (shared structure, org-specific content customized at seed)
BASE_PLATFORMS = [
    ("LinkedIn", "Narrative post + image / document carousel", "Daily", "08:15", "Tier 1",
     "{idea}. First person, professional. Add carousel."),
    ("Instagram", "Reel + Story", "Daily", "08:30", "Tier 1",
     "Instagram Reel: {idea}. Vertical video, captions on-screen. Story teaser."),
    ("Instagram", "Story poll / Q&A / BTS - evening", "Daily", "20:00", "Tier 1",
     "Instagram Story: poll or Q&A about {idea}."),
    ("TikTok", "Vertical video (15-30s), hook in 3s", "Daily", "08:45", "Tier 1",
     "TikTok: {idea}. Hook in first 3 seconds. One tip only."),
    ("YouTube Shorts", "Vertical video (<=60s), loop-friendly single tip", "Daily", "09:00", "Tier 1",
     "YouTube Short: {idea}. Single tip, loop-friendly."),
    ("Facebook", "Post + link preview", "Daily", "09:15", "Tier 1",
     "Facebook post: {idea}. Link preview + short summary."),
    ("Reddit", "Value-first post (rotating subreddit)", "Daily", "12:00", "Tier 1",
     "Reddit post: {idea}. Value-first, no hard sell. Follow sub rules."),
    ("Pinterest", "Infographic / cheat-sheet pin", "Daily", "13:00", "Tier 1",
     "Pinterest pin: infographic or cheat sheet about {idea}."),
    ("Threads", "Casual thought / question - evening", "Daily", "18:00", "Tier 1",
     "Threads: casual thought or question about {idea}."),
    ("YouTube (long-form)", "Tutorial / architecture deep-dive", "Weekly", "Fri/Sun", "Tier 2",
     "YouTube tutorial: {idea}. Full walkthrough."),
    ("Dev.to", "Technical article / tutorial", "Weekly", "Tue/Thu", "Tier 2",
     "Dev.to article: {idea}. Code-heavy tutorial."),
    ("Medium", "Narrative / thought-leadership article", "Weekly", "Thu", "Tier 2",
     "Medium article: {idea}. Narrative, polished."),
    ("Hacker News", "Launch post / blog link", "As needed", "Launch day", "Tier 3",
     "Hacker News launch: {idea}. Factual title, link to article."),
    ("Product Hunt", "Product / feature launch", "As needed", "Launch day", "Tier 3",
     "Product Hunt launch: {idea}. Maker-centric page."),
    ("GitHub", "README / Discussions / repo", "Ongoing", "As needed", "Tier 3",
     "GitHub: update README or start Discussion about {idea}."),
]

WEEKLY_PLAN_TEMPLATE = [
    ("Mon", "Build-in-public update", "X thread, LinkedIn, IG Reel, TikTok, YT Shorts, FB, Reddit, Pinterest", "", "pending", ""),
    ("Tue", "Code snippet / tutorial", "X tip, LinkedIn post, IG carousel, TikTok, YT Shorts, FB, Reddit, Pinterest", "Dev.to article", "pending", ""),
    ("Wed", "Architecture / stack decision", "X thread, LinkedIn narrative, IG Reel, TikTok, YT Shorts, FB, Reddit, Pinterest", "", "pending", ""),
    ("Thu", "Case study / client win", "X thread, LinkedIn post + doc, IG carousel, TikTok, YT Shorts, FB, Reddit, Pinterest", "Medium article", "pending", ""),
    ("Fri", "Tooling / dev-tool review", "X tip, LinkedIn post, IG Reel, TikTok, YT Shorts, FB, Reddit, Pinterest", "YouTube long-form (edit)", "pending", ""),
    ("Sat", "Community / engagement", "X replies, Threads question, IG Story Q&A, Reddit comment drop", "", "pending", ""),
    ("Sun", "Planning / rest", "Schedule next week", "YouTube long-form (publish)", "pending", ""),
]


def org_name_to_slug(name):
    slug = name.lower().strip()
    slug = "".join(c if c.isalnum() else "-" for c in slug)
    while "--" in slug:
        slug = slug.replace("--", "-")
    slug = slug.strip("-")
    return slug or "org"


def seed_org(org_id, org_name):
    """Seed platforms + weekly plan for a new organization."""
    db = get_db()
    # Customize weekly plan core ideas per org
    weekly = []
    for dow, idea, t1, t2, status, notes in WEEKLY_PLAN_TEMPLATE:
        weekly.append((dow, idea, t1, t2, status, notes))
    db.executemany(
        "INSERT INTO weekly_plan (org_id, day_of_week, core_idea, tier1_outputs, tier2_outputs, status, notes) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(org_id,) + w for w in weekly],
    )
    platforms = []
    for p in BASE_PLATFORMS:
        platforms.append((org_id,) + p)
    db.executemany(
        "INSERT INTO platforms (org_id, name, format, frequency, best_time, tier, default_content) VALUES (?, ?, ?, ?, ?, ?, ?)",
        platforms,
    )
    db.commit()


def seed_default_orgs():
    db = get_db()
    count = db.execute("SELECT COUNT(*) AS c FROM organizations").fetchone()["c"]
    if count > 0:
        return
    default_orgs = [
        "Custom Software Engineering Company",
        "Printshop / Branding Company",
        "Guesthouse / Hospitality Company",
        "Tour and Travel Company",
    ]
    for name in default_orgs:
        slug = org_name_to_slug(name)
        # ensure unique slug
        base = slug
        i = 2
        while db.execute("SELECT id FROM organizations WHERE slug = ?", (slug,)).fetchone():
            slug = base + "-" + str(i)
            i += 1
        cur = db.execute("INSERT INTO organizations (name, slug) VALUES (?, ?)", (name, slug))
        org_id = cur.lastrowid
        seed_org(org_id, name)
    db.commit()


def get_current_org_id():
    """Return the selected org id, defaulting to the first org."""
    org_id = session.get("org_id")
    if not org_id:
        row = get_db().execute("SELECT id FROM organizations ORDER BY id LIMIT 1").fetchone()
        org_id = row["id"] if row else None
        session["org_id"] = org_id
    return org_id


def parse_iso_date(value, field="date"):
    """Parse an ISO date, raising a user-facing ValueError on bad input."""
    text = "" if value is None else str(value).strip()
    if not text:
        raise ValueError(f"{field} is required")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{field} must be a valid date in YYYY-MM-DD format")


def require_org_access(resource_org_id):
    """Return an error response when the resource is outside the session org."""
    current = session.get("org_id")
    if current is None:
        return jsonify({"error": "no organization selected"}), 403
    try:
        if int(current) != int(resource_org_id):
            return jsonify({"error": "forbidden: resource belongs to another organization"}), 403
    except (TypeError, ValueError):
        return jsonify({"error": "forbidden"}), 403
    return None


def ensure_tasks_for_date(org_id, task_date):
    db = get_db()
    dow = date.fromisoformat(task_date).strftime("%a")
    wp = db.execute(
        "SELECT core_idea FROM weekly_plan WHERE org_id = ? AND day_of_week = ?",
        (org_id, dow),
    ).fetchone()
    core_idea = wp["core_idea"] if wp else ""
    platforms = db.execute(
        "SELECT * FROM platforms WHERE org_id = ? AND active = 1 ORDER BY tier, best_time",
        (org_id,),
    ).fetchall()
    existing = {
        row["platform_id"]
        for row in db.execute(
            "SELECT platform_id FROM daily_tasks WHERE org_id = ? AND task_date = ?",
            (org_id, task_date),
        ).fetchall()
    }
    for p in platforms:
        if p["id"] in existing:
            continue
        content = p["default_content"] or ""
        if "{idea}" in content and core_idea:
            content = content.replace("{idea}", core_idea)
        db.execute(
            "INSERT INTO daily_tasks (org_id, task_date, platform_id, status, content) VALUES (?, ?, ?, 'pending', ?)",
            (org_id, task_date, p["id"], content),
        )
    db.commit()


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def extract_document_text(file_path, file_type):
    """Extract text from an uploaded document. Returns (text, error)."""
    text = ""
    error = None
    try:
        if file_type == "pdf":
            try:
                import PyPDF2
                with open(file_path, "rb") as f:
                    reader = PyPDF2.PdfReader(f)
                    for page in reader.pages:
                        try:
                            text += (page.extract_text() or "") + "\n"
                        except Exception:
                            continue
            except Exception as e:
                error = f"PDF extraction unavailable: {e}"
        elif file_type == "docx":
            try:
                import docx
                d = docx.Document(file_path)
                for para in d.paragraphs:
                    text += para.text + "\n"
                for table in d.tables:
                    for row in table.rows:
                        cells = [c.text for c in row.cells]
                        text += " | ".join(cells) + "\n"
            except Exception as e:
                error = f"DOCX extraction unavailable: {e}"
        elif file_type == "txt":
            try:
                with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except Exception as e:
                error = f"TXT extraction unavailable: {e}"
        elif file_type == "csv":
            try:
                import csv
                with open(file_path, "r", encoding="utf-8", errors="replace", newline="") as f:
                    reader = csv.reader(f)
                    for row in reader:
                        text += ", ".join(row) + "\n"
            except Exception as e:
                error = f"CSV extraction unavailable: {e}"
        elif file_type == "xlsx":
            try:
                import openpyxl
                wb = openpyxl.load_workbook(file_path, read_only=True)
                for sheet in wb.sheetnames:
                    ws = wb[sheet]
                    text += f"Sheet: {sheet}\n"
                    for row in ws.iter_rows(values_only=True):
                        text += ", ".join(str(c) for c in row if c is not None) + "\n"
            except Exception as e:
                error = f"XLSX extraction unavailable: {e}"
        elif file_type == "md":
            try:
                with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except Exception as e:
                error = f"MD extraction unavailable: {e}"
    except Exception as e:
        error = f"Extraction failed: {e}"
    return text, error


_BOOTSTRAPPED = False


def bootstrap():
    """Initialize the database and seed defaults exactly once per process."""
    global _BOOTSTRAPPED
    if _BOOTSTRAPPED:
        return
    init_db()
    seed_default_orgs()
    _BOOTSTRAPPED = True


@app.before_request
def before_request():
    bootstrap()
    # Ensure an org is selected
    if "org_id" not in session:
        row = get_db().execute("SELECT id FROM organizations ORDER BY id LIMIT 1").fetchone()
        if row:
            session["org_id"] = row["id"]


# ---------- Routes ----------

@app.route("/")
def index():
    org_id = get_current_org_id()
    return redirect(url_for("dashboard", org_id=org_id))


@app.route("/manifest.webmanifest")
def web_manifest():
    response = send_from_directory(
        os.path.join(BASE_DIR, "static"),
        "manifest.webmanifest",
        mimetype="application/manifest+json",
    )
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.route("/sw.js")
def service_worker():
    response = send_from_directory(
        os.path.join(BASE_DIR, "static"),
        "sw.js",
        mimetype="application/javascript",
    )
    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache"
    return response


def _pretty_timestamp(value):
    if not value:
        return ""
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00").replace(" ", "T"))
        return parsed.strftime("%b %d, %H:%M")
    except (TypeError, ValueError):
        return text[:16]


def _format_bytes(value):
    size = float(value or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} GB"


def _date_series(start_d, end_d):
    days = []
    current = start_d
    while current <= end_d:
        days.append(current)
        current += timedelta(days=1)
    return days


def _content_format_label(raw_format):
    value = (raw_format or "").lower()
    if "reel" in value:
        return "Reels"
    if "story" in value or "stories" in value:
        return "Stories"
    if "carousel" in value:
        return "Carousels"
    if "video" in value or "short" in value:
        return "Videos"
    if "article" in value or "tutorial" in value or "narrative" in value or "deep-dive" in value:
        return "Articles"
    if "image" in value or "infographic" in value or "pin" in value:
        return "Images"
    if "post" in value or "reply" in value or "comment" in value or "thread" in value or "text" in value:
        return "Text posts"
    return "Other"


def _metrics_filters():
    today = date.today()
    range_key = (request.args.get("range") or "30").strip()
    allowed = {"today", "7", "30", "90", "month", "last_month", "custom"}
    if range_key not in allowed:
        range_key = "30"

    if range_key == "today":
        start_d = end_d = today
    elif range_key == "7":
        start_d, end_d = today - timedelta(days=6), today
    elif range_key == "90":
        start_d, end_d = today - timedelta(days=89), today
    elif range_key == "month":
        start_d, end_d = today.replace(day=1), today
    elif range_key == "last_month":
        first_this_month = today.replace(day=1)
        end_last_month = first_this_month - timedelta(days=1)
        start_d, end_d = end_last_month.replace(day=1), end_last_month
    elif range_key == "custom":
        try:
            start_d = parse_iso_date(request.args.get("start") or today.isoformat(), "start")
            end_d = parse_iso_date(request.args.get("end") or today.isoformat(), "end")
        except ValueError:
            start_d, end_d = today - timedelta(days=29), today
    else:
        start_d, end_d = today - timedelta(days=29), today

    if start_d > end_d:
        start_d, end_d = end_d, start_d
    if (end_d - start_d).days > 366:
        start_d = end_d - timedelta(days=366)

    platform_id = request.args.get("platform", type=int)
    pillar = (request.args.get("pillar") or "").strip()
    campaign = (request.args.get("campaign") or "").strip()
    labels = {
        "today": "Today",
        "7": "Last 7 days",
        "30": "Last 30 days",
        "90": "Last 90 days",
        "month": "This month",
        "last_month": "Last month",
        "custom": "Custom range",
    }
    return {
        "range": range_key,
        "start": start_d,
        "end": end_d,
        "start_iso": start_d.isoformat(),
        "end_iso": end_d.isoformat(),
        "label": labels.get(range_key, "Last 30 days"),
        "platform_id": platform_id,
        "pillar": pillar,
        "campaign": campaign,
    }


def _task_filter_clause(filters, start_iso=None, end_iso=None, alias="dt", idea_alias="ci", platform_alias="p"):
    clauses = [
        f"{alias}.org_id = ?",
        f"{alias}.deleted = 0",
        f"{alias}.task_date IS NOT NULL",
        f"{alias}.task_date BETWEEN ? AND ?",
    ]
    params = [
        None,
        start_iso or filters["start_iso"],
        end_iso or filters["end_iso"],
    ]
    if filters.get("platform_id"):
        clauses.append(f"{alias}.platform_id = ?")
        params.append(filters["platform_id"])
    if filters.get("pillar"):
        clauses.append(f"COALESCE({idea_alias}.pillar, '') = ?")
        params.append(filters["pillar"])
    if filters.get("campaign"):
        clauses.append(f"COALESCE({idea_alias}.campaign, '') = ?")
        params.append(filters["campaign"])
    return " AND ".join(clauses), params


def _task_stats(db, org_id, filters, start_iso, end_iso):
    where, params = _task_filter_clause(filters, start_iso, end_iso)
    params[0] = org_id
    row = db.execute(
        f"""
        SELECT COUNT(*) AS scheduled,
               COALESCE(SUM(CASE WHEN dt.status = 'done' THEN 1 ELSE 0 END), 0) AS completed,
               COALESCE(SUM(CASE WHEN dt.status = 'pending' THEN 1 ELSE 0 END), 0) AS pending,
               COALESCE(SUM(CASE WHEN dt.status = 'skip' THEN 1 ELSE 0 END), 0) AS skipped,
               COUNT(DISTINCT dt.task_date) AS active_days
        FROM daily_tasks dt
        JOIN platforms p ON p.id = dt.platform_id
        LEFT JOIN content_ideas ci ON ci.id = dt.idea_id
        WHERE {where}
        """,
        params,
    ).fetchone()
    stats = dict(row) if row else {}
    scheduled = int(stats.get("scheduled") or 0)
    completed = int(stats.get("completed") or 0)
    stats.update({
        "scheduled": scheduled,
        "completed": completed,
        "pending": int(stats.get("pending") or 0),
        "skipped": int(stats.get("skipped") or 0),
        "active_days": int(stats.get("active_days") or 0),
        "completion_rate": round((completed / scheduled) * 100, 1) if scheduled else None,
    })
    return stats


def _idea_filter_clause(filters, start_iso, end_iso):
    clauses = [
        "ci.org_id = ?",
        "date(ci.created_at) BETWEEN date(?) AND date(?)",
    ]
    params = [None, start_iso, end_iso]
    if filters.get("platform_id"):
        clauses.append("ci.platform_id = ?")
        params.append(filters["platform_id"])
    if filters.get("pillar"):
        clauses.append("COALESCE(ci.pillar, '') = ?")
        params.append(filters["pillar"])
    if filters.get("campaign"):
        clauses.append("COALESCE(ci.campaign, '') = ?")
        params.append(filters["campaign"])
    return " AND ".join(clauses), params



@app.route("/org/<int:org_id>/dashboard")
def dashboard(org_id):
    db = get_db()
    org = db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    if not org:
        return redirect(url_for("index"))
    session["org_id"] = org_id

    today = date.today()
    today_iso = today.isoformat()
    week_end = (today + timedelta(days=7)).isoformat()

    def count(sql, params):
        row = db.execute(sql, params).fetchone()
        return row["c"] if row else 0

    total_tasks = count(
        "SELECT COUNT(*) AS c FROM daily_tasks WHERE org_id = ? AND deleted = 0", (org_id,)
    )
    scheduled_tasks = count(
        """
        SELECT COUNT(*) AS c FROM daily_tasks
        WHERE org_id = ? AND deleted = 0 AND task_date IS NOT NULL
        """,
        (org_id,),
    )
    unscheduled_tasks = count(
        """
        SELECT COUNT(*) AS c FROM daily_tasks
        WHERE org_id = ? AND deleted = 0 AND task_date IS NULL
        """,
        (org_id,),
    )
    done_tasks = count(
        "SELECT COUNT(*) AS c FROM daily_tasks WHERE org_id = ? AND deleted = 0 AND status = 'done'",
        (org_id,),
    )
    pending_tasks = count(
        "SELECT COUNT(*) AS c FROM daily_tasks WHERE org_id = ? AND deleted = 0 AND status = 'pending'",
        (org_id,),
    )
    overdue_tasks = count(
        """
        SELECT COUNT(*) AS c FROM daily_tasks
        WHERE org_id = ? AND deleted = 0 AND status = 'pending' AND task_date < ?
        """,
        (org_id, today_iso),
    )
    today_total = count(
        "SELECT COUNT(*) AS c FROM daily_tasks WHERE org_id = ? AND deleted = 0 AND task_date = ?",
        (org_id, today_iso),
    )
    today_done = count(
        """
        SELECT COUNT(*) AS c FROM daily_tasks
        WHERE org_id = ? AND deleted = 0 AND task_date = ? AND status = 'done'
        """,
        (org_id, today_iso),
    )
    upcoming_7 = count(
        """
        SELECT COUNT(*) AS c FROM daily_tasks
        WHERE org_id = ? AND deleted = 0 AND task_date BETWEEN ? AND ?
        """,
        (org_id, today_iso, week_end),
    )
    ideas_total = count("SELECT COUNT(*) AS c FROM content_ideas WHERE org_id = ?", (org_id,))
    ideas_active = count(
        """
        SELECT COUNT(*) AS c FROM content_ideas
        WHERE org_id = ? AND status NOT IN ('archived', 'published')
        """,
        (org_id,),
    )
    ideas_in_review = count(
        "SELECT COUNT(*) AS c FROM content_ideas WHERE org_id = ? AND status = 'in-progress'",
        (org_id,),
    )
    ideas_approved = count(
        "SELECT COUNT(*) AS c FROM content_ideas WHERE org_id = ? AND status = 'approved'",
        (org_id,),
    )
    ideas_published = count(
        "SELECT COUNT(*) AS c FROM content_ideas WHERE org_id = ? AND status = 'published'",
        (org_id,),
    )
    matches_pending = count(
        """
        SELECT COUNT(*) AS c FROM organization_activity_matches
        WHERE org_id = ? AND review_status = 'pending' AND COALESCE(dismissed_at, '') = ''
        """,
        (org_id,),
    )
    pct = round((done_tasks / total_tasks) * 100, 1) if total_tasks else 0
    today_pct = round((today_done / today_total) * 100, 1) if today_total else 0

    task_select = """
        SELECT dt.id, dt.task_date, dt.status, dt.content, dt.title, dt.link, dt.idea_id,
               dt.created_at,
               p.id AS platform_id, p.name, p.format, p.tier,
               COALESCE(NULLIF(dt.best_time, ''), p.best_time) AS best_time
        FROM daily_tasks dt
        JOIN platforms p ON p.id = dt.platform_id
        WHERE dt.org_id = ? AND dt.deleted = 0
    """
    today_tasks = [
        dict(r)
        for r in db.execute(
            task_select + " AND dt.task_date = ? ORDER BY best_time, p.tier",
            (org_id, today_iso),
        ).fetchall()
    ]
    overdue_list = [
        dict(r)
        for r in db.execute(
            task_select
            + " AND dt.status = 'pending' AND dt.task_date < ? ORDER BY dt.task_date ASC, best_time LIMIT 6",
            (org_id, today_iso),
        ).fetchall()
    ]
    upcoming_rows = db.execute(
        task_select
        + " AND dt.status != 'done' AND dt.task_date >= ? AND dt.task_date <= ? ORDER BY dt.task_date, best_time, p.tier LIMIT 8",
        (org_id, today_iso, (today + timedelta(days=21)).isoformat()),
    ).fetchall()
    upcoming_tasks = []
    for row in upcoming_rows:
        task = dict(row)
        task_date = row["task_date"] or ""
        task["is_today"] = task_date == today_iso
        try:
            task["date_label"] = "Today" if task_date == today_iso else date.fromisoformat(task_date).strftime("%b %d")
        except ValueError:
            task["date_label"] = task_date
        task["display_title"] = task.get("title") or task.get("name") or "Untitled content"
        upcoming_tasks.append(task)

    review_ideas = [
        dict(r)
        for r in db.execute(
            """
            SELECT ci.id, ci.title, ci.pillar, ci.priority, ci.status, ci.created_at,
                   p.name AS platform_name
            FROM content_ideas ci
            LEFT JOIN platforms p ON p.id = ci.platform_id
            WHERE ci.org_id = ? AND ci.status = 'in-progress'
            ORDER BY ci.created_at DESC LIMIT 4
            """,
            (org_id,),
        ).fetchall()
    ]
    approved_ideas = [
        dict(r)
        for r in db.execute(
            """
            SELECT ci.id, ci.title, ci.pillar, ci.priority, ci.status, ci.created_at,
                   p.name AS platform_name
            FROM content_ideas ci
            LEFT JOIN platforms p ON p.id = ci.platform_id
            WHERE ci.org_id = ? AND ci.status = 'approved'
            ORDER BY ci.created_at DESC LIMIT 4
            """,
            (org_id,),
        ).fetchall()
    ]
    attention_count = overdue_tasks + len(review_ideas) + len(approved_ideas)

    recent_ideas = [
        dict(r)
        for r in db.execute(
            """
            SELECT ci.id, ci.title, ci.pillar, ci.status, ci.priority, ci.created_at,
                   ci.updated_at, ci.converted_task_id, p.name AS platform_name
            FROM content_ideas ci
            LEFT JOIN platforms p ON p.id = ci.platform_id
            WHERE ci.org_id = ?
            ORDER BY COALESCE(NULLIF(ci.updated_at, ''), ci.created_at) DESC, ci.id DESC
            LIMIT 4
            """,
            (org_id,),
        ).fetchall()
    ]
    matched_intel = [
        dict(r)
        for r in db.execute(
            """
            SELECT m.id, m.relevance_score, m.relevance_level, m.review_status, m.saved_at,
                   m.dismissed_at, m.content_idea_id, ga.title, ga.description, ga.category,
                   ga.source_name, ga.source_url, ga.published_at, ga.discovered_at
            FROM organization_activity_matches m
            JOIN global_activities ga ON ga.id = m.activity_id
            WHERE m.org_id = ? AND ga.status = 'active' AND COALESCE(m.dismissed_at, '') = ''
            ORDER BY m.relevance_score DESC, ga.published_at DESC
            LIMIT 4
            """,
            (org_id,),
        ).fetchall()
    ]

    activity_range = (request.args.get("activity_range") or "30").strip()
    if activity_range not in {"7", "30", "90"}:
        activity_range = "30"
    visible_days = int(activity_range)
    days_before = visible_days // 2
    days_after = visible_days - 1 - days_before
    activity_start = today - timedelta(days=days_before)
    activity_end = today + timedelta(days=days_after)
    activity_start_iso = activity_start.isoformat()
    activity_end_iso = activity_end.isoformat()
    schedule_by_day = {
        row["day"]: dict(row)
        for row in db.execute(
            """
            SELECT task_date AS day, COUNT(*) AS total,
                   COALESCE(SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END), 0) AS completed
            FROM daily_tasks
            WHERE org_id = ? AND deleted = 0 AND task_date BETWEEN ? AND ?
            GROUP BY task_date
            """,
            (org_id, activity_start_iso, activity_end_iso),
        ).fetchall()
    }
    ideas_by_day = {
        row["day"]: row["total"]
        for row in db.execute(
            """
            SELECT date(created_at) AS day, COUNT(*) AS total
            FROM content_ideas
            WHERE org_id = ? AND date(created_at) BETWEEN ? AND ?
            GROUP BY date(created_at)
            """,
            (org_id, activity_start_iso, activity_end_iso),
        ).fetchall()
    }
    signals_by_day = {
        row["day"]: row["total"]
        for row in db.execute(
            """
            SELECT date(reviewed_at) AS day, COUNT(*) AS total
            FROM organization_activity_matches
            WHERE org_id = ? AND COALESCE(reviewed_at, '') != ''
              AND date(reviewed_at) BETWEEN ? AND ?
            GROUP BY date(reviewed_at)
            """,
            (org_id, activity_start_iso, activity_end_iso),
        ).fetchall()
    }
    activity_series = []
    for day in _date_series(activity_start, activity_end):
        key = day.isoformat()
        schedule = schedule_by_day.get(key, {})
        activity_series.append({
            "date": key,
            "label": day.strftime("%a"),
            "full_label": day.strftime("%b %d"),
            "scheduled": schedule.get("total", 0) or 0,
            "completed": schedule.get("completed", 0) or 0,
            "ideas": ideas_by_day.get(key, 0) or 0,
            "signals": signals_by_day.get(key, 0) or 0,
        })

    recent_activity = []
    recent_task_rows = db.execute(
        task_select + " ORDER BY dt.created_at DESC, dt.id DESC LIMIT 6",
        (org_id,),
    ).fetchall()
    for row in recent_task_rows:
        recent_activity.append({
            "kind": "content",
            "title": row["title"] or row["name"] or "Untitled content",
            "detail": f"{row['name']} · {row['status']}",
            "timestamp": row["created_at"],
            "timestamp_label": _pretty_timestamp(row["created_at"]),
            "task_id": row["id"],
            "href": "",
        })
    recent_idea_rows = db.execute(
        """
        SELECT id, title, status, created_at, updated_at
        FROM content_ideas WHERE org_id = ?
        ORDER BY COALESCE(NULLIF(updated_at, ''), created_at) DESC, id DESC LIMIT 6
        """,
        (org_id,),
    ).fetchall()
    for row in recent_idea_rows:
        stamp = row["updated_at"] or row["created_at"]
        recent_activity.append({
            "kind": "idea",
            "title": row["title"],
            "detail": f"Idea · {row['status']}",
            "timestamp": stamp,
            "timestamp_label": _pretty_timestamp(stamp),
            "task_id": None,
            "idea_id": row["id"],
            "href": "",
        })
    recent_signal_rows = db.execute(
        """
        SELECT m.id, m.reviewed_at, ga.title
        FROM organization_activity_matches m
        JOIN global_activities ga ON ga.id = m.activity_id
        WHERE m.org_id = ? AND COALESCE(m.reviewed_at, '') != ''
        ORDER BY m.reviewed_at DESC LIMIT 4
        """,
        (org_id,),
    ).fetchall()
    for row in recent_signal_rows:
        recent_activity.append({
            "kind": "signal",
            "title": row["title"],
            "detail": "Intelligence signal reviewed",
            "timestamp": row["reviewed_at"],
            "timestamp_label": _pretty_timestamp(row["reviewed_at"]),
            "task_id": None,
            "href": url_for("intelligence", org_id=org_id),
        })

    def _activity_sort_key(item):
        try:
            return datetime.fromisoformat(str(item.get("timestamp") or "").replace(" ", "T"))
        except (TypeError, ValueError):
            return datetime.min

    recent_activity.sort(key=_activity_sort_key, reverse=True)
    recent_activity = recent_activity[:8]

    profile_row = db.execute(
        "SELECT * FROM company_profiles WHERE org_id = ?", (org_id,)
    ).fetchone()
    profile = dict(profile_row) if profile_row else {}
    active_campaigns = count(
        "SELECT COUNT(*) AS c FROM company_context WHERE org_id = ? AND status = 'active'",
        (org_id,),
    )
    watch_topics = count(
        "SELECT COUNT(*) AS c FROM company_watch_topics WHERE org_id = ? AND active = 1",
        (org_id,),
    )
    social_profiles = count(
        "SELECT COUNT(*) AS c FROM company_social_profiles WHERE org_id = ?", (org_id,)
    )
    org_pillars = count(
        "SELECT COUNT(*) AS c FROM company_content_pillars WHERE org_id = ? AND active = 1",
        (org_id,),
    )
    quality_row = db.execute(
        "SELECT AVG(quality_score) AS quality FROM content_generation_history WHERE org_id = ?",
        (org_id,),
    ).fetchone()
    quality_avg = round(quality_row["quality"], 1) if quality_row and quality_row["quality"] is not None else None

    hour = datetime.now().hour
    greeting = "Good morning" if hour < 12 else ("Good afternoon" if hour < 18 else "Good evening")
    orgs = db.execute("SELECT * FROM organizations ORDER BY name").fetchall()
    return render_template(
        "dashboard.html",
        orgs=orgs,
        current_org=org,
        org_id=org_id,
        greeting=greeting,
        today=today,
        today_iso=today_iso,
        total_tasks=total_tasks,
        scheduled_tasks=scheduled_tasks,
        unscheduled_tasks=unscheduled_tasks,
        done_tasks=done_tasks,
        pending_tasks=pending_tasks,
        overdue_tasks=overdue_tasks,
        today_total=today_total,
        today_done=today_done,
        today_pct=today_pct,
        upcoming_7=upcoming_7,
        ideas_total=ideas_total,
        ideas_active=ideas_active,
        ideas_in_review=ideas_in_review,
        ideas_approved=ideas_approved,
        ideas_published=ideas_published,
        matches_pending=matches_pending,
        pct=pct,
        today_tasks=today_tasks,
        overdue_list=overdue_list,
        upcoming_tasks=upcoming_tasks,
        review_ideas=review_ideas,
        approved_ideas=approved_ideas,
        attention_count=attention_count,
        recent_ideas=recent_ideas,
        matched_intel=matched_intel,
        recent_activity=recent_activity,
        activity_series=activity_series,
        activity_start=activity_start_iso,
        activity_end=activity_end_iso,
        activity_range=activity_range,
        profile=profile,
        active_campaigns=active_campaigns,
        watch_topics=watch_topics,
        social_profiles=social_profiles,
        org_pillars=org_pillars,
        quality_avg=quality_avg,
    )


@app.route("/org/<int:org_id>/agenda")
def agenda(org_id):
    db = get_db()
    org = db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    if not org:
        return redirect(url_for("index"))
    session["org_id"] = org_id
    today = date.today()
    start = today
    end = today + timedelta(days=30)
    rows = db.execute(
        """
        SELECT dt.id, dt.task_date, dt.status, dt.title, dt.content, dt.link, dt.notes,
               p.id AS platform_id, p.name, p.format, p.tier, p.default_content,
               COALESCE(NULLIF(dt.best_time, ''), p.best_time) AS best_time
        FROM daily_tasks dt
        JOIN platforms p ON p.id = dt.platform_id
        WHERE dt.org_id = ? AND dt.deleted = 0 AND dt.task_date BETWEEN ? AND ?
        ORDER BY dt.task_date, best_time, p.tier
        """,
        (org_id, start.isoformat(), end.isoformat()),
    ).fetchall()
    groups = {}
    for row in rows:
        task = dict(row)
        task["has_content"] = bool(task.get("content") and task.get("content") != task.get("default_content"))
        groups.setdefault(row["task_date"], []).append(task)
    days = []
    for offset in range(31):
        day = start + timedelta(days=offset)
        key = day.isoformat()
        if key in groups:
            day_tasks = groups[key]
            total = len(day_tasks)
            done = sum(1 for t in day_tasks if t["status"] == "done")
            pending = sum(1 for t in day_tasks if t["status"] == "pending")
            days.append({
                "date": key,
                "label": "Today" if offset == 0 else day.strftime("%A, %d %B"),
                "short": day.strftime("%a %d %b"),
                "is_today": offset == 0,
                "tasks": day_tasks,
                "total": total,
                "done": done,
                "pending": pending,
                "pct": int((done / total) * 100) if total else 0,
            })
    orgs = db.execute("SELECT * FROM organizations ORDER BY name").fetchall()
    platforms = db.execute(
        "SELECT * FROM platforms WHERE org_id = ? ORDER BY tier, name",
        (org_id,),
    ).fetchall()
    total_range = sum(d["total"] for d in days)
    done_range = sum(d["done"] for d in days)
    return render_template(
        "agenda.html",
        orgs=orgs,
        current_org=org,
        org_id=org_id,
        days=days,
        platforms=platforms,
        range_start=start,
        range_end=end,
        today=date.today(),
        total_range=total_range,
        done_range=done_range,
        pct_range=int((done_range / total_range) * 100) if total_range else 0,
    )


@app.route("/org/<int:org_id>/day")
def day_view(org_id):
    db = get_db()
    org = db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    if not org:
        return redirect(url_for("index"))
    session["org_id"] = org_id
    try:
        selected = parse_iso_date(request.args.get("date") or date.today().isoformat(), "date")
    except ValueError:
        selected = date.today()
    rows = db.execute(
        """
        SELECT dt.id, dt.task_date, dt.status, dt.title, dt.content, dt.link, dt.notes,
               p.id AS platform_id, p.name, p.format, p.tier, p.default_content,
               COALESCE(NULLIF(dt.best_time, ''), p.best_time) AS best_time
        FROM daily_tasks dt
        JOIN platforms p ON p.id = dt.platform_id
        WHERE dt.org_id = ? AND dt.deleted = 0 AND dt.task_date = ?
        ORDER BY best_time, p.tier
        """,
        (org_id, selected.isoformat()),
    ).fetchall()
    tasks = []
    for r in rows:
        t = dict(r)
        t["has_content"] = bool(t.get("content") and t.get("content") != t.get("default_content"))
        tasks.append(t)

    def _time_key(task):
        value = (task.get("best_time") or "").strip()
        if re.match(r"^([01]\d|2[0-3]):[0-5]\d$", value):
            return (0, value, (task.get("name") or ""))
        return (1, value.lower(), (task.get("name") or ""))

    tasks.sort(key=_time_key)
    done = sum(1 for t in tasks if t["status"] == "done")
    pending = sum(1 for t in tasks if t["status"] == "pending")
    skipped = sum(1 for t in tasks if t["status"] == "skip")
    drafted = sum(1 for t in tasks if t["has_content"])
    orgs = db.execute("SELECT * FROM organizations ORDER BY name").fetchall()
    return render_template(
        "day.html",
        orgs=orgs,
        current_org=org,
        org_id=org_id,
        selected=selected,
        tasks=tasks,
        done=done,
        pending=pending,
        skipped=skipped,
        drafted=drafted,
        pct=int((done / len(tasks)) * 100) if tasks else 0,
        prev_day=selected - timedelta(days=1),
        next_day=selected + timedelta(days=1),
        today=date.today(),
    )


@app.route("/org/<int:org_id>/monthly-calendar")
@app.route("/org/<int:org_id>/monthly-calendar/<int:year>/<int:month>")
def monthly_calendar(org_id, year=None, month=None):
    db = get_db()
    if not db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone():
        return redirect(url_for("index"))
    session["org_id"] = org_id
    today = date.today()
    year = year or today.year
    month = month or today.month

    first = date(year, month, 1)
    if month == 12:
        last = date(year + 1, 1, 1) - timedelta(days=1)
        next_month = date(year + 1, 1, 1)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
        next_month = date(year, month + 1, 1)
    prev_month = first - timedelta(days=1)

    rows = db.execute(
        """
        SELECT dt.id, dt.task_date, dt.status, dt.title, dt.content, dt.link, dt.notes,
               p.id AS platform_id, p.name, p.format, p.best_time, p.tier, p.default_content
        FROM daily_tasks dt
        JOIN platforms p ON p.id = dt.platform_id
        WHERE dt.org_id = ? AND dt.task_date BETWEEN ? AND ? AND dt.deleted = 0
        ORDER BY dt.task_date, p.tier, p.best_time
        """,
        (org_id, first.isoformat(), last.isoformat()),
    ).fetchall()

    tasks_by_date = {}
    for r in rows:
        task = dict(r)
        task["has_content"] = bool(task.get("content") and task.get("content") != task.get("default_content"))
        tasks_by_date.setdefault(r["task_date"], []).append(task)

    cal = monthcalendar(year, month)
    weeks = []
    calendar_days = []
    for week in cal:
        week_days = []
        for day in week:
            if day == 0:
                week_days.append(None)
            else:
                dt = date(year, month, day)
                day_tasks = tasks_by_date.get(dt.isoformat(), [])
                total = len(day_tasks)
                done = sum(1 for t in day_tasks if t["status"] == "done")
                pending = sum(1 for t in day_tasks if t["status"] == "pending")
                pct = int((done / total) * 100) if total else 0
                week_days.append({
                    "date": dt,
                    "iso": dt.isoformat(),
                    "tasks": day_tasks,
                    "used_ids": [t["platform_id"] for t in day_tasks],
                    "is_today": dt == today,
                    "total": total,
                    "done": done,
                    "pending": pending,
                    "pct": pct,
                })
                calendar_days.append({
                    "date": dt.isoformat(),
                    "weekday": dt.strftime("%A"),
                    "label": dt.strftime("%a %d %b"),
                    "is_today": dt == today,
                    "is_past": dt < today,
                    "total": total,
                    "done": done,
                    "pending": pending,
                    "pct": pct,
                    "tasks": [
                        {
                            "id": t["id"],
                            "platform_id": t["platform_id"],
                            "name": t["name"],
                            "title": t.get("title") or "",
                            "format": t.get("format") or "",
                            "best_time": t.get("best_time") or "",
                            "tier": t.get("tier") or "",
                            "status": t.get("status") or "pending",
                            "has_content": bool(t.get("has_content")),
                        }
                        for t in day_tasks
                    ],
                })
        weeks.append(week_days)

    orgs = db.execute("SELECT * FROM organizations ORDER BY name").fetchall()
    current = db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    platform_rows = db.execute(
        "SELECT * FROM platforms WHERE org_id = ? ORDER BY tier, name",
        (org_id,),
    ).fetchall()
    platforms = [dict(p) for p in platform_rows]
    active_platform_count = sum(1 for p in platforms if p.get("active"))

    all_tasks = [t for arr in tasks_by_date.values() for t in arr]
    month_stats = {
        "total": len(all_tasks),
        "done": sum(1 for t in all_tasks if t["status"] == "done"),
        "pending": sum(1 for t in all_tasks if t["status"] == "pending"),
        "skipped": sum(1 for t in all_tasks if t["status"] == "skip"),
        "drafted": sum(1 for t in all_tasks if t.get("has_content")),
        "active_platforms": active_platform_count,
    }
    month_stats["pct"] = (
        int((month_stats["done"] / month_stats["total"]) * 100) if month_stats["total"] else 0
    )
    tiers = sorted({p.get("tier") or "Uncategorized" for p in platforms})
    platforms_data = [
        {
            "id": p["id"],
            "name": p.get("name") or "",
            "format": p.get("format") or "",
            "tier": p.get("tier") or "",
            "active": bool(p.get("active")),
        }
        for p in platforms
    ]
    return render_template(
        "monthly_calendar.html",
        year=year, month=month, month_name=month_name[month],
        weeks=weeks, prev=prev_month, next=next_month, today=today,
        orgs=orgs, current_org=current, org_id=org_id, platforms=platforms,
        month_stats=month_stats, tiers=tiers, platforms_data=platforms_data,
        calendar_days=calendar_days,
    )


@app.route("/org/<int:org_id>/calendar")
def calendar(org_id):
    db = get_db()
    if not db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone():
        return redirect(url_for("index"))
    session["org_id"] = org_id
    today = date.today()
    start_arg = request.args.get("start")
    if start_arg:
        try:
            anchor = parse_iso_date(start_arg, "start")
        except ValueError:
            anchor = today
    else:
        anchor = today
    start = anchor - timedelta(days=anchor.weekday())
    end = start + timedelta(days=6)
    days = []
    for i in range(7):
        d = start + timedelta(days=i)
        rows = (
            db.execute(
                """
                SELECT dt.id, dt.task_date, dt.status, dt.title, dt.content,
                       p.id AS platform_id, p.name, p.format, p.tier, p.default_content,
                       COALESCE(NULLIF(dt.best_time, ''), p.best_time) AS best_time
                FROM daily_tasks dt
                JOIN platforms p ON p.id = dt.platform_id
                WHERE dt.org_id = ? AND dt.task_date = ? AND dt.deleted = 0
                ORDER BY best_time
                """,
                (org_id, d.isoformat()),
            )
            .fetchall()
        )
        day_tasks = []
        for r in rows:
            t = dict(r)
            t["has_content"] = bool(t.get("content") and t.get("content") != t.get("default_content"))
            day_tasks.append(t)
        total = len(day_tasks)
        done = sum(1 for t in day_tasks if t["status"] == "done")
        pending = sum(1 for t in day_tasks if t["status"] == "pending")
        days.append({
            "date": d.isoformat(),
            "label": d.strftime("%a %b %d"),
            "weekday": d.strftime("%A"),
            "short": d.strftime("%a"),
            "day_num": d.strftime("%d"),
            "month": d.strftime("%b"),
            "is_today": d == today,
            "is_past": d < today,
            "tasks": day_tasks,
            "total": total,
            "done": done,
            "pending": pending,
            "pct": int((done / total) * 100) if total else 0,
        })
    orgs = db.execute("SELECT * FROM organizations ORDER BY name").fetchall()
    current = db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    platforms = db.execute(
        "SELECT * FROM platforms WHERE org_id = ? ORDER BY tier, name",
        (org_id,),
    ).fetchall()
    prev_week = start - timedelta(days=7)
    next_week = start + timedelta(days=7)
    if start.month == end.month:
        week_label = f"{start.strftime('%b %d')} – {end.strftime('%d, %Y')}"
    else:
        week_label = f"{start.strftime('%b %d')} – {end.strftime('%b %d, %Y')}"
    return render_template(
        "calendar.html", days=days, week_start=start.isoformat(),
        week_label=week_label, prev_week=prev_week, next_week=next_week,
        today=today, platforms=platforms,
        orgs=orgs, current_org=current, org_id=org_id,
    )


SCHEDULER_TASK_SQL = """
    SELECT dt.id, dt.task_date, dt.status, dt.title, dt.content, dt.link, dt.notes,
           dt.created_at, p.id AS platform_id, p.name AS platform, p.format, p.tier,
           p.default_content,
           COALESCE(NULLIF(dt.best_time, ''), p.best_time) AS best_time
    FROM daily_tasks dt
    JOIN platforms p ON p.id = dt.platform_id
    WHERE dt.org_id = ? AND dt.deleted = 0
"""


def _scheduler_range(args):
    """Return the requested board range, defaulting to four weeks from Monday."""
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    default_start = monday
    default_end = monday + timedelta(days=27)
    start_arg = args.get("start")
    end_arg = args.get("end")
    try:
        if start_arg:
            start_d = parse_iso_date(start_arg, "start")
            end_d = parse_iso_date(end_arg, "end") if end_arg else start_d + timedelta(days=27)
        elif end_arg:
            end_d = parse_iso_date(end_arg, "end")
            start_d = end_d - timedelta(days=27)
        else:
            start_d, end_d = default_start, default_end
    except ValueError:
        start_d, end_d = default_start, default_end
    if end_d < start_d:
        start_d, end_d = end_d, start_d
    if (end_d - start_d).days > 92:
        end_d = start_d + timedelta(days=92)
    return start_d, end_d


def _scheduler_payload(org_id, start_d, end_d):
    db = get_db()
    scheduled_rows = db.execute(
        SCHEDULER_TASK_SQL
        + " AND dt.task_date BETWEEN ? AND ? ORDER BY dt.task_date, best_time, p.tier, dt.id",
        (org_id, start_d.isoformat(), end_d.isoformat()),
    ).fetchall()
    unscheduled_rows = db.execute(
        SCHEDULER_TASK_SQL
        + " AND dt.task_date IS NULL ORDER BY p.tier, dt.created_at DESC, dt.id DESC",
        (org_id,),
    ).fetchall()

    by_date = {}
    for row in scheduled_rows:
        task = dict(row)
        task["is_custom"] = bool(task.get("content") and task.get("content") != task.get("default_content"))
        by_date.setdefault(task["task_date"], []).append(task)

    unscheduled = []
    for row in unscheduled_rows:
        task = dict(row)
        task["is_custom"] = bool(task.get("content") and task.get("content") != task.get("default_content"))
        unscheduled.append(task)

    day_count = (end_d - start_d).days + 1
    all_days = [start_d + timedelta(days=i) for i in range(day_count)]
    weeks = []
    for offset in range(0, len(all_days), 7):
        week_dates = all_days[offset:offset + 7]
        week_start = week_dates[0]
        week_end = week_dates[-1]
        if week_start.month == week_end.month:
            week_label = f"{week_start.strftime('%b %d')}–{week_end.strftime('%d')}"
        else:
            week_label = f"{week_start.strftime('%b %d')}–{week_end.strftime('%b %d')}"
        days = []
        total = 0
        for day in week_dates:
            tasks = by_date.get(day.isoformat(), [])
            total += len(tasks)
            days.append({
                "iso": day.isoformat(),
                "weekday": day.strftime("%A"),
                "short": day.strftime("%a"),
                "number": day.strftime("%d"),
                "month": day.strftime("%b"),
                "label": day.strftime("%A %d"),
                "is_today": day == date.today(),
                "is_past": day < date.today(),
                "tasks": tasks,
                "count": len(tasks),
            })
        weeks.append({
            "start": week_start.isoformat(),
            "end": week_end.isoformat(),
            "label": week_label,
            "days": days,
            "count": total,
        })

    return {
        "start": start_d.isoformat(),
        "end": end_d.isoformat(),
        "prev_start": (start_d - timedelta(days=7)).isoformat(),
        "next_start": (start_d + timedelta(days=7)).isoformat(),
        "today": date.today().isoformat(),
        "weeks": weeks,
        "unscheduled": unscheduled,
        "scheduled_count": sum(week["count"] for week in weeks),
        "unscheduled_count": len(unscheduled),
    }


@app.route("/api/scheduler", methods=["GET"])
def api_scheduler():
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"error": "no organization selected"}), 400
    start_d, end_d = _scheduler_range(request.args)
    return jsonify(_scheduler_payload(org_id, start_d, end_d))


@app.route("/org/<int:org_id>/scheduler")
def scheduler(org_id):
    db = get_db()
    if not db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone():
        return redirect(url_for("index"))
    session["org_id"] = org_id
    start_d, end_d = _scheduler_range(request.args)
    payload = _scheduler_payload(org_id, start_d, end_d)
    platforms = db.execute(
        "SELECT * FROM platforms WHERE org_id = ? ORDER BY tier, name",
        (org_id,),
    ).fetchall()
    orgs = db.execute("SELECT * FROM organizations ORDER BY name").fetchall()
    current = db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    return render_template(
        "scheduler.html",
        payload=payload,
        platforms=platforms,
        start=payload["start"],
        end=payload["end"],
        prev_start=payload["prev_start"],
        next_start=payload["next_start"],
        orgs=orgs,
        current_org=current,
        org_id=org_id,
    )


@app.route("/org/<int:org_id>/platforms")
def platforms(org_id):
    db = get_db()
    if not db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone():
        return redirect(url_for("index"))
    session["org_id"] = org_id
    today = date.today()
    platform_rows = db.execute(
        "SELECT * FROM platforms WHERE org_id = ? ORDER BY tier, name, id",
        (org_id,),
    ).fetchall()

    stats_rows = db.execute(
        """
        SELECT platform_id,
               COUNT(*) AS scheduled_count,
               SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS completed_count,
               SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending_count,
               SUM(CASE WHEN status = 'skip' THEN 1 ELSE 0 END) AS skipped_count,
               MAX(CASE WHEN status = 'done' THEN task_date END) AS last_completed
        FROM daily_tasks
        WHERE org_id = ? AND deleted = 0 AND task_date IS NOT NULL
        GROUP BY platform_id
        """,
        (org_id,),
    ).fetchall()
    stats = {row["platform_id"]: dict(row) for row in stats_rows}

    next_rows = db.execute(
        """
        SELECT platform_id, MIN(task_date) AS next_scheduled
        FROM daily_tasks
        WHERE org_id = ? AND deleted = 0 AND task_date IS NOT NULL AND task_date >= ?
        GROUP BY platform_id
        """,
        (org_id, today.isoformat()),
    ).fetchall()
    next_map = {row["platform_id"]: row["next_scheduled"] for row in next_rows}

    horizon = (today + timedelta(days=30)).isoformat()
    scheduled_30 = db.execute(
        "SELECT COUNT(*) AS c FROM daily_tasks "
        "WHERE org_id = ? AND deleted = 0 AND task_date BETWEEN ? AND ?",
        (org_id, today.isoformat(), horizon),
    ).fetchone()["c"]

    platform_list = []
    for row in platform_rows:
        p = dict(row)
        s = stats.get(p["id"], {})
        p["scheduled_count"] = s.get("scheduled_count") or 0
        p["completed_count"] = s.get("completed_count") or 0
        p["pending_count"] = s.get("pending_count") or 0
        p["skipped_count"] = s.get("skipped_count") or 0
        p["last_completed"] = s.get("last_completed")
        p["next_scheduled"] = next_map.get(p["id"])
        p["has_content"] = bool(p.get("default_content"))
        match = re.search(r"\d+", p.get("tier") or "")
        p["tier_num"] = int(match.group()) if match else 0
        platform_list.append(p)

    active_count = sum(1 for p in platform_list if p["active"])
    inactive_count = len(platform_list) - active_count
    tier1_count = sum(1 for p in platform_list if p["tier_num"] == 1)
    kpis = {
        "total": len(platform_list),
        "active": active_count,
        "paused": inactive_count,
        "tier1": tier1_count,
        "scheduled_30": scheduled_30,
    }

    tier_groups = {}
    for p in platform_list:
        tier_groups.setdefault(p["tier_num"] or 0, []).append(p)
    tier_meta = {
        1: {"title": "Tier 1", "sub": "Daily channels"},
        2: {"title": "Tier 2", "sub": "Weekly channels"},
        3: {"title": "Tier 3", "sub": "As-needed channels"},
    }

    freq_counts = {}
    for p in platform_list:
        key = (p.get("frequency") or "Unspecified").strip() or "Unspecified"
        freq_counts[key] = freq_counts.get(key, 0) + 1
    freq_rows = [
        {"label": label, "count": count}
        for label, count in sorted(freq_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    tier_rows = [
        {
            "num": num,
            "title": tier_meta.get(num, {}).get("title", f"Tier {num}" if num else "Uncategorized"),
            "sub": tier_meta.get(num, {}).get("sub", "Other channels"),
            "count": len(items),
        }
        for num, items in sorted(tier_groups.items())
    ]

    orgs = db.execute("SELECT * FROM organizations ORDER BY name").fetchall()
    current = db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    return render_template(
        "platforms.html",
        platforms=platform_list,
        platform_tier_groups=tier_groups,
        tier_meta=tier_meta,
        tier_rows=tier_rows,
        freq_rows=freq_rows,
        kpis=kpis,
        today=today,
        orgs=orgs,
        current_org=current,
        org_id=org_id,
    )


@app.route("/org/<int:org_id>/ideas")
def ideas(org_id):
    db = get_db()
    if not db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone():
        return redirect(url_for("index"))
    session["org_id"] = org_id
    idea_rows = db.execute(
        """
        SELECT ci.*, p.name AS platform_name,
               COALESCE(t.linked_count, 0) AS linked_task_count
        FROM content_ideas ci
        LEFT JOIN platforms p ON p.id = ci.platform_id
        LEFT JOIN (
            SELECT idea_id, COUNT(*) AS linked_count
            FROM daily_tasks WHERE deleted = 0
            GROUP BY idea_id
        ) t ON t.idea_id = ci.id
        WHERE ci.org_id = ?
        ORDER BY ci.created_at DESC, ci.id DESC
        """,
        (org_id,),
    ).fetchall()
    idea_list = [dict(r) for r in idea_rows]
    counts = {key: 0 for key in ("idea", "in-progress", "approved", "scheduled", "published", "archived")}
    for row in idea_list:
        status = row.get("status") or "idea"
        counts[status] = counts.get(status, 0) + 1
    metrics = {
        "total": len(idea_list),
        "ideas": counts.get("idea", 0),
        "in_review": counts.get("in-progress", 0),
        "approved": counts.get("approved", 0),
        "scheduled": counts.get("scheduled", 0) + counts.get("published", 0),
        "archived": counts.get("archived", 0),
        "published": counts.get("published", 0),
        "linked": sum(1 for row in idea_list if row.get("converted_task_id") or row.get("linked_task_count")),
    }
    pillars = sorted({row.get("pillar") for row in idea_list if row.get("pillar")})
    platforms = db.execute(
        "SELECT id, name, format, frequency, best_time, tier, active "
        "FROM platforms WHERE org_id = ? AND active = 1 ORDER BY tier, name, id",
        (org_id,),
    ).fetchall()
    orgs = db.execute("SELECT * FROM organizations ORDER BY name").fetchall()
    current = db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    return render_template(
        "ideas.html", ideas=idea_list, metrics=metrics, pillars=pillars,
        platforms=[dict(r) for r in platforms], orgs=orgs,
        current_org=current, org_id=org_id,
    )


def _idea_stats(db, org_id, filters, start_iso, end_iso):
    where, params = _idea_filter_clause(filters, start_iso, end_iso)
    params[0] = org_id
    row = db.execute(
        f"""
        SELECT COUNT(*) AS total,
               COALESCE(SUM(CASE WHEN ci.status = 'idea' THEN 1 ELSE 0 END), 0) AS ideas,
               COALESCE(SUM(CASE WHEN ci.status = 'in-progress' THEN 1 ELSE 0 END), 0) AS in_review,
               COALESCE(SUM(CASE WHEN ci.status = 'approved' THEN 1 ELSE 0 END), 0) AS approved,
               COALESCE(SUM(CASE WHEN ci.status = 'scheduled' THEN 1 ELSE 0 END), 0) AS scheduled,
               COALESCE(SUM(CASE WHEN ci.status = 'published' THEN 1 ELSE 0 END), 0) AS published,
               COALESCE(SUM(CASE WHEN ci.status = 'archived' THEN 1 ELSE 0 END), 0) AS archived
        FROM content_ideas ci
        WHERE {where}
        """,
        params,
    ).fetchone()
    values = dict(row) if row else {}
    return {key: int(values.get(key) or 0) for key in (
        "total", "ideas", "in_review", "approved", "scheduled", "published", "archived"
    )}


def _change_pct(current, previous):
    if current is None or previous in (None, 0):
        return None
    return round(((current - previous) / previous) * 100, 1)


def _new_perf_bucket():
    return {field: 0 for field in METRIC_FIELDS}


def _add_perf_bucket(bucket, metrics, clamp=False):
    for field in METRIC_FIELDS:
        if field in ("spend", "revenue"):
            value = float((metrics or {}).get(field) or 0)
            if clamp and value < 0:
                value = 0.0
            bucket[field] = round(float(bucket.get(field, 0) or 0) + value, 2)
        else:
            value = int(round(float((metrics or {}).get(field) or 0)))
            if clamp and value < 0:
                value = 0
            bucket[field] = int(bucket.get(field, 0) or 0) + value


def _metrics_performance_data(db, org_id, filters, task_rows):
    buckets = {"platform": {}, "format": {}, "pillar": {}, "campaign": {}}
    total_bucket = _new_perf_bucket()
    by_task = {}
    series_buckets = {}
    sources = set()
    for task in task_rows:
        entries = _task_perf_entries(db, task["id"])
        daily_rows = _task_perf_daily(db, task["id"])
        if not entries and not daily_rows:
            continue
        snapshot = build_performance_snapshot(entries, daily_rows, None, None)
        if not snapshot["has_data"]:
            continue
        metrics = snapshot["metrics"]
        sources.add(snapshot["source"])
        by_task[task["id"]] = metrics
        _add_perf_bucket(total_bucket, metrics)
        if task.get("platform_id") is not None:
            _add_perf_bucket(
                buckets["platform"].setdefault(task["platform_id"], _new_perf_bucket()), metrics
            )
        _add_perf_bucket(
            buckets["format"].setdefault(_content_format_label(task.get("platform_format")), _new_perf_bucket()), metrics
        )
        if task.get("idea_pillar"):
            _add_perf_bucket(buckets["pillar"].setdefault(task["idea_pillar"], _new_perf_bucket()), metrics)
        if task.get("idea_campaign"):
            _add_perf_bucket(buckets["campaign"].setdefault(task["idea_campaign"], _new_perf_bucket()), metrics)
        for increment in snapshot["increments"]:
            day = str(increment.get("date") or "")[:10]
            if not day or day < filters["start_iso"] or day > filters["end_iso"]:
                continue
            _add_perf_bucket(series_buckets.setdefault(day, _new_perf_bucket()), increment, clamp=True)
    source = "mixed" if len(sources) > 1 else (next(iter(sources)) if sources else "none")
    return {
        "has_data": bool(sources),
        "source": source,
        "totals": derive_metrics(total_bucket),
        "by_task": by_task,
        "by_platform": {k: derive_metrics(v) for k, v in buckets["platform"].items()},
        "by_format": {k: derive_metrics(v) for k, v in buckets["format"].items()},
        "by_pillar": {k: derive_metrics(v) for k, v in buckets["pillar"].items()},
        "by_campaign": {k: derive_metrics(v) for k, v in buckets["campaign"].items()},
        "series": {k: derive_metrics(v) for k, v in series_buckets.items()},
    }


def _build_metrics_payload(db, org_id, filters):
    start_d = filters["start"]
    end_d = filters["end"]
    start_iso = filters["start_iso"]
    end_iso = filters["end_iso"]
    period_days = (end_d - start_d).days + 1
    previous_end = start_d - timedelta(days=1)
    previous_start = previous_end - timedelta(days=period_days - 1)

    current_tasks = _task_stats(db, org_id, filters, start_iso, end_iso)
    previous_tasks = _task_stats(
        db, org_id, filters, previous_start.isoformat(), previous_end.isoformat()
    )
    current_ideas = _idea_stats(db, org_id, filters, start_iso, end_iso)
    previous_ideas = _idea_stats(
        db, org_id, filters, previous_start.isoformat(), previous_end.isoformat()
    )

    where, params = _task_filter_clause(filters)
    params[0] = org_id
    task_rows = [
        dict(row)
        for row in db.execute(
            f"""
            SELECT dt.id, dt.task_date, dt.status, dt.title, dt.content,
                   p.id AS platform_id, p.name AS platform_name, p.format AS platform_format,
                   COALESCE(NULLIF(dt.best_time, ''), p.best_time) AS best_time,
                   ci.pillar AS idea_pillar, ci.campaign AS idea_campaign,
                   (SELECT MAX(gh.quality_score)
                    FROM content_generation_history gh
                    WHERE gh.task_id = dt.id) AS quality_score
            FROM daily_tasks dt
            JOIN platforms p ON p.id = dt.platform_id
            LEFT JOIN content_ideas ci ON ci.id = dt.idea_id
            WHERE {where}
            ORDER BY dt.task_date DESC, dt.id DESC
            """,
            params,
        ).fetchall()
    ]

    performance = _metrics_performance_data(db, org_id, filters, task_rows)

    social_rows = db.execute(
        "SELECT platform, verification_status FROM company_social_profiles WHERE org_id = ?",
        (org_id,),
    ).fetchall()
    social_map = {
        (row["platform"] or "").strip().lower(): row["verification_status"] or "unchecked"
        for row in social_rows
    }

    platform_map = {}
    for task in task_rows:
        key = task["platform_name"] or "Unassigned"
        item = platform_map.setdefault(key, {
            "id": task["platform_id"],
            "name": key,
            "scheduled": 0,
            "completed": 0,
            "pending": 0,
            "formats": set(),
            "external_available": False,
            "connection": social_map.get(key.strip().lower(), "not_connected"),
        })
        item["scheduled"] += 1
        if task["status"] == "done":
            item["completed"] += 1
        elif task["status"] == "pending":
            item["pending"] += 1
        item["formats"].add(_content_format_label(task["platform_format"]))
    platform_rows = []
    for item in platform_map.values():
        item["formats"] = sorted(item["formats"])
        item["format_count"] = len(item["formats"])
        item["completion_rate"] = (
            round((item["completed"] / item["scheduled"]) * 100, 1) if item["scheduled"] else None
        )
        item["external"] = {
            "reach": None,
            "impressions": None,
            "engagement": None,
            "engagement_rate": None,
            "audience_growth": None,
        }
        platform_rows.append(item)
    platform_rows.sort(key=lambda row: (-row["scheduled"], row["name"].lower()))
    max_platform_volume = max((row["scheduled"] for row in platform_rows), default=0)
    for row in platform_rows:
        row["share"] = round((row["scheduled"] / max_platform_volume) * 100, 1) if max_platform_volume else 0
        perf_row = performance["by_platform"].get(row["id"])
        if perf_row:
            row["external_available"] = True
            row["external"] = {
                "reach": perf_row.get("reach"),
                "impressions": perf_row.get("impressions"),
                "engagement": perf_row.get("engagements"),
                "engagement_rate": perf_row.get("engagement_rate"),
                "spend": perf_row.get("spend"),
                "conversions": perf_row.get("conversions"),
                "audience_growth": None,
            }

    format_map = {}
    for task in task_rows:
        label = _content_format_label(task["platform_format"])
        item = format_map.setdefault(label, {
            "name": label,
            "scheduled": 0,
            "completed": 0,
            "pending": 0,
        })
        item["scheduled"] += 1
        if task["status"] == "done":
            item["completed"] += 1
        elif task["status"] == "pending":
            item["pending"] += 1
    format_rows = list(format_map.values())
    for item in format_rows:
        item["completion_rate"] = (
            round((item["completed"] / item["scheduled"]) * 100, 1) if item["scheduled"] else None
        )
        item["external"] = {
            "reach": None,
            "impressions": None,
            "engagement": None,
            "engagement_rate": None,
        }
        perf_row = performance["by_format"].get(item["name"])
        if perf_row:
            item["external"] = {
                "reach": perf_row.get("reach"),
                "impressions": perf_row.get("impressions"),
                "engagement": perf_row.get("engagements"),
                "engagement_rate": perf_row.get("engagement_rate"),
                "spend": perf_row.get("spend"),
            }
    format_rows.sort(key=lambda row: (-row["scheduled"], row["name"].lower()))

    idea_where, idea_params = _idea_filter_clause(filters, start_iso, end_iso)
    idea_params[0] = org_id
    idea_rows = [
        dict(row)
        for row in db.execute(
            f"""
            SELECT ci.id, ci.title, ci.status, ci.priority, ci.pillar, ci.campaign,
                   ci.created_at, ci.converted_task_id, p.name AS platform_name
            FROM content_ideas ci
            LEFT JOIN platforms p ON p.id = ci.platform_id
            WHERE {idea_where}
            ORDER BY ci.created_at DESC, ci.id DESC
            """,
            idea_params,
        ).fetchall()
    ]

    org_pillars = [
        row["name"]
        for row in db.execute(
            """
            SELECT name FROM company_content_pillars
            WHERE org_id = ? AND active = 1 ORDER BY sort_order, name
            """,
            (org_id,),
        ).fetchall()
        if row["name"]
    ]
    pillar_names = list(dict.fromkeys(org_pillars + [
        row["pillar"] for row in idea_rows if row["pillar"]
    ]))
    if filters.get("pillar") and filters["pillar"] not in pillar_names:
        pillar_names.append(filters["pillar"])

    pillar_rows = []
    for name in pillar_names:
        linked_tasks = [task for task in task_rows if task["idea_pillar"] == name]
        linked_ideas = [idea for idea in idea_rows if idea["pillar"] == name]
        pillar_rows.append({
            "name": name,
            "ideas": len(linked_ideas),
            "in_review": sum(1 for idea in linked_ideas if idea["status"] == "in-progress"),
            "approved": sum(1 for idea in linked_ideas if idea["status"] == "approved"),
            "scheduled": len(linked_tasks),
            "completed": sum(1 for task in linked_tasks if task["status"] == "done"),
            "completion_rate": (
                round((sum(1 for task in linked_tasks if task["status"] == "done") / len(linked_tasks)) * 100, 1)
                if linked_tasks else None
            ),
        })
    pillar_rows.sort(key=lambda row: (-row["scheduled"], -row["ideas"], row["name"].lower()))

    context_rows = db.execute(
        """
        SELECT title, category, start_date, end_date, status
        FROM company_context WHERE org_id = ? ORDER BY created_at DESC
        """,
        (org_id,),
    ).fetchall()
    context_map = {row["title"]: dict(row) for row in context_rows if row["title"]}
    campaign_names = list(dict.fromkeys(
        list(context_map.keys()) + [row["campaign"] for row in idea_rows if row["campaign"]]
    ))
    if filters.get("campaign") and filters["campaign"] not in campaign_names:
        campaign_names.append(filters["campaign"])
    campaign_rows = []
    for name in campaign_names:
        linked_ideas = [idea for idea in idea_rows if idea["campaign"] == name]
        linked_tasks = [task for task in task_rows if task["idea_campaign"] == name]
        context = context_map.get(name, {})
        campaign_rows.append({
            "name": name,
            "start_date": context.get("start_date") or "",
            "end_date": context.get("end_date") or "",
            "status": context.get("status") or "unlinked",
            "ideas": len(linked_ideas),
            "scheduled": len(linked_tasks),
            "completed": sum(1 for task in linked_tasks if task["status"] == "done"),
            "external": {
                "reach": None,
                "engagement": None,
                "engagement_rate": None,
                "conversions": None,
            },
        })
        perf_campaign = performance["by_campaign"].get(name)
        if perf_campaign:
            campaign_rows[-1]["external"] = {
                "reach": perf_campaign.get("reach"),
                "engagement": perf_campaign.get("engagements"),
                "engagement_rate": perf_campaign.get("engagement_rate"),
                "conversions": perf_campaign.get("conversions"),
            }
    campaign_rows.sort(key=lambda row: (-row["scheduled"], -row["ideas"], row["name"].lower()))

    task_day_rows = {
        row["day"]: dict(row)
        for row in db.execute(
            f"""
            SELECT dt.task_date AS day,
                   COUNT(*) AS scheduled,
                   COALESCE(SUM(CASE WHEN dt.status = 'done' THEN 1 ELSE 0 END), 0) AS completed
            FROM daily_tasks dt
            JOIN platforms p ON p.id = dt.platform_id
            LEFT JOIN content_ideas ci ON ci.id = dt.idea_id
            WHERE {where}
            GROUP BY dt.task_date
            """,
            params,
        ).fetchall()
    }
    idea_day_rows = {
        row["day"]: row["total"]
        for row in db.execute(
            f"""
            SELECT date(ci.created_at) AS day, COUNT(*) AS total
            FROM content_ideas ci
            WHERE {idea_where}
            GROUP BY date(ci.created_at)
            """,
            idea_params,
        ).fetchall()
    }
    series = []
    for day in _date_series(start_d, end_d):
        key = day.isoformat()
        counts = task_day_rows.get(key, {})
        perf_day = performance["series"].get(key)
        series.append({
            "date": key,
            "label": day.strftime("%a"),
            "full_label": day.strftime("%b %d"),
            "scheduled": counts.get("scheduled", 0) or 0,
            "completed": counts.get("completed", 0) or 0,
            "ideas": idea_day_rows.get(key, 0) or 0,
            "reach": perf_day.get("reach") if perf_day else None,
            "impressions": perf_day.get("impressions") if perf_day else None,
            "engagement": perf_day.get("engagements") if perf_day else None,
            "engagement_rate": perf_day.get("engagement_rate") if perf_day else None,
        })

    max_day = max((item["scheduled"] for item in series), default=0)
    heatmap_cells = [None] * start_d.weekday()
    for item in series:
        count = item["scheduled"]
        if count <= 0 or max_day <= 0:
            level = 0
        else:
            level = min(4, max(1, int((count / max_day) * 4 + 0.999)))
        heatmap_cells.append({
            "date": item["date"],
            "label": item["full_label"],
            "scheduled": count,
            "completed": item["completed"],
            "level": level,
        })

    completed_rows = [task for task in task_rows if task["status"] == "done"]
    top_source = completed_rows if completed_rows else task_rows
    top_source.sort(
        key=lambda task: (
            task["task_date"] or "",
            float(task["quality_score"] or 0),
            task["id"],
        ),
        reverse=True,
    )
    top_content = []
    for task in top_source[:6]:
        perf_task = performance["by_task"].get(task["id"]) or {}
        top_content.append({
            "id": task["id"],
            "title": task["title"] or task["platform_name"] or "Untitled content",
            "platform": task["platform_name"],
            "task_date": task["task_date"],
            "status": task["status"],
            "quality_score": task["quality_score"],
            "reach": perf_task.get("reach") if perf_task else None,
            "impressions": perf_task.get("impressions") if perf_task else None,
            "engagement": perf_task.get("engagements") if perf_task else None,
            "engagement_rate": perf_task.get("engagement_rate") if perf_task else None,
        })

    selected_platform = None
    if filters.get("platform_id"):
        platform_row = db.execute(
            "SELECT id, name, format FROM platforms WHERE id = ? AND org_id = ?",
            (filters["platform_id"], org_id),
        ).fetchone()
        if platform_row:
            selected_platform = dict(platform_row)

    active_filters = []
    if selected_platform:
        active_filters.append({
            "label": "Platform",
            "value": selected_platform["name"] + (f" · {selected_platform['format']}" if selected_platform.get("format") else ""),
        })
    if filters.get("pillar"):
        active_filters.append({"label": "Pillar", "value": filters["pillar"]})
    if filters.get("campaign"):
        active_filters.append({"label": "Campaign", "value": filters["campaign"]})

    top_platform = platform_rows[0] if platform_rows else None
    pending_total = current_tasks["pending"]
    source_messages = {
        "api": "API-synced performance from Meta Ads insights is included alongside workflow metrics.",
        "manual": "Reach, impressions and engagement are self-reported from manual check-ins; no platform analytics integration is connected.",
        "mixed": "Performance combines API-synced Meta Ads data and self-reported manual check-ins.",
    }
    external_state = {
        "connected": performance["has_data"],
        "source": performance["source"],
        "message": source_messages.get(
            performance["source"],
            "No platform analytics integration is connected. Reach, impressions, engagement, audience and conversion metrics are unavailable.",
        ),
        "sources": [
            {
                "platform": row["platform"],
                "status": row["verification_status"] or "unchecked",
            }
            for row in social_rows
        ],
    }

    insights = []
    if top_platform:
        share = round((top_platform["scheduled"] / current_tasks["scheduled"]) * 100, 1) if current_tasks["scheduled"] else 0
        insights.append({
            "tone": "info",
            "title": f"{top_platform['name']} carries the largest publishing load",
            "explanation": "Scheduled volume is concentrated on one platform in the selected reporting period.",
            "supporting": f"{top_platform['scheduled']} of {current_tasks['scheduled']} scheduled items ({share}%).",
            "action": "Open scheduler",
            "href": url_for("scheduler", org_id=org_id),
        })
    if pending_total:
        insights.append({
            "tone": "warning",
            "title": "Workflow completion is lagging scheduled volume",
            "explanation": "Pending calendar items remain in the selected period. Completion is a workflow state, not verified publication.",
            "supporting": f"{current_tasks['completed']} completed · {pending_total} pending · {current_tasks['scheduled']} scheduled.",
            "action": "Review pending work",
            "href": url_for("scheduler", org_id=org_id),
        })
    if current_ideas["in_review"]:
        insights.append({
            "tone": "accent",
            "title": "Ideas are waiting for review",
            "explanation": "Review-stage ideas delay the handoff into scheduled production.",
            "supporting": f"{current_ideas['in_review']} ideas in review · {current_ideas['approved']} approved.",
            "action": "Open ideas",
            "href": url_for("ideas", org_id=org_id),
        })
    if external_state["sources"] and not performance["has_data"]:
        insights.append({
            "tone": "warning",
            "title": "Performance measurement is not connected",
            "explanation": "Social profiles are configured, but no authorized analytics source is supplying measured reach or engagement.",
            "supporting": f"{len(external_state['sources'])} social profile(s) configured · 0 analytics sources connected.",
            "action": "Review platforms",
            "href": url_for("platforms", org_id=org_id),
        })
    if performance["has_data"]:
        perf_totals_insight = performance["totals"]
        insights.append({
            "tone": "info",
            "title": "Performance data is available for this period",
            "explanation": "Reach, impressions and engagement reflect the performance data source shown for this organization.",
            "supporting": (
                f"{perf_totals_insight.get('impressions', 0):,} impressions · "
                f"{perf_totals_insight.get('reach', 0):,} reach · "
                f"{perf_totals_insight.get('engagements', 0):,} engagements."
            ),
            "action": "Open metrics",
            "href": url_for("metrics", org_id=org_id),
        })
    if not insights:
        insights.append({
            "tone": "info",
            "title": "No activity in the selected period",
            "explanation": "There is not enough operational data in this reporting range to identify a pattern.",
            "supporting": "Adjust the date range or generate content to begin measuring operations.",
            "action": "Open scheduler",
            "href": url_for("scheduler", org_id=org_id),
        })

    perf_totals = performance["totals"]
    perf_state = {
        "api": "api synced", "manual": "self-reported", "mixed": "mixed sources",
    }.get(performance["source"], "unavailable")
    perf_value = (lambda key: perf_totals.get(key) if performance["has_data"] else None)
    report_summary = [
        {"label": "Scheduled content", "value": current_tasks["scheduled"], "state": "measured"},
        {"label": "Completed content", "value": current_tasks["completed"], "state": "workflow"},
        {"label": "Completion rate", "value": current_tasks["completion_rate"], "state": "calculated"},
        {"label": "Ideas created", "value": current_ideas["total"], "state": "measured"},
        {"label": "Verified published content", "value": None, "state": "unavailable"},
        {"label": "Reach", "value": perf_value("reach"), "state": perf_state if performance["has_data"] else "unavailable"},
        {"label": "Impressions", "value": perf_value("impressions"), "state": perf_state if performance["has_data"] else "unavailable"},
        {"label": "Engagement", "value": perf_value("engagements"), "state": perf_state if performance["has_data"] else "unavailable"},
        {"label": "Audience growth", "value": None, "state": "unavailable"},
    ]

    filter_options = {
        "platforms": [
            dict(row)
            for row in db.execute(
                "SELECT id, name, format FROM platforms WHERE org_id = ? AND active = 1 ORDER BY tier, name, format",
                (org_id,),
            ).fetchall()
        ],
        "pillars": list(dict.fromkeys(org_pillars + [
            row["pillar"]
            for row in db.execute(
                "SELECT DISTINCT pillar FROM content_ideas WHERE org_id = ? AND COALESCE(pillar, '') != ''",
                (org_id,),
            ).fetchall()
        ])),
        "campaigns": list(dict.fromkeys(
            [row["title"] for row in context_rows if row["title"]] + [
                row["campaign"]
                for row in db.execute(
                    "SELECT DISTINCT campaign FROM content_ideas WHERE org_id = ? AND COALESCE(campaign, '') != ''",
                    (org_id,),
                ).fetchall()
            ]
        )),
    }

    return {
        "filters": filters,
        "current_tasks": current_tasks,
        "previous_tasks": previous_tasks,
        "current_ideas": current_ideas,
        "previous_ideas": previous_ideas,
        "changes": {
            "scheduled": _change_pct(current_tasks["scheduled"], previous_tasks["scheduled"]),
            "completed": _change_pct(current_tasks["completed"], previous_tasks["completed"]),
            "ideas": _change_pct(current_ideas["total"], previous_ideas["total"]),
        },
        "series": series,
        "heatmap_cells": heatmap_cells,
        "platforms": platform_rows,
        "formats": format_rows,
        "pillars": pillar_rows,
        "campaigns": campaign_rows,
        "top_content": top_content,
        "ideas": idea_rows,
        "insights": insights,
        "external": external_state,
        "performance": performance,
        "top_platform": top_platform,
        "active_filters": active_filters,
        "selected_platform": selected_platform,
        "filter_options": filter_options,
        "report_summary": report_summary,
        "period_label": f"{start_d.strftime('%b %d, %Y')} – {end_d.strftime('%b %d, %Y')}",
        "previous_period_label": f"{previous_start.strftime('%b %d')} – {previous_end.strftime('%b %d')}",
    }


@app.route("/org/<int:org_id>/metrics")
def metrics(org_id):
    db = get_db()
    current = db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    if not current:
        return redirect(url_for("index"))
    session["org_id"] = org_id
    filters = _metrics_filters()
    payload = _build_metrics_payload(db, org_id, filters)
    orgs = db.execute("SELECT * FROM organizations ORDER BY name").fetchall()
    return render_template(
        "metrics.html",
        orgs=orgs,
        current_org=current,
        org_id=org_id,
        **payload,
    )


@app.route("/org/<int:org_id>/metrics/export.csv")
def metrics_export(org_id):
    db = get_db()
    if not db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone():
        return redirect(url_for("index"))
    session["org_id"] = org_id
    filters = _metrics_filters()
    payload = _build_metrics_payload(db, org_id, filters)
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output)
    writer.writerow(["Metrics export"])
    writer.writerow(["Organization", db.execute(
        "SELECT name FROM organizations WHERE id = ?", (org_id,)
    ).fetchone()["name"]])
    writer.writerow(["Reporting period", payload["period_label"]])
    writer.writerow(["Date range", filters["start_iso"], filters["end_iso"]])
    writer.writerow(["Platform filter", payload["selected_platform"]["name"] if payload["selected_platform"] else "All platforms"])
    writer.writerow(["Pillar filter", filters["pillar"] or "All pillars"])
    writer.writerow(["Campaign filter", filters["campaign"] or "All campaigns"])
    writer.writerow([])
    writer.writerow(["Summary", "Value", "Data state"])
    for item in payload["report_summary"]:
        writer.writerow([item["label"], "Unavailable" if item["value"] is None else item["value"], item["state"]])
    writer.writerow([])
    writer.writerow(["Publishing consistency"])
    writer.writerow(["Scheduled", "Completed", "Pending", "Skipped", "Active days", "Average per active day"])
    active_days = payload["current_tasks"]["active_days"]
    writer.writerow([
        payload["current_tasks"]["scheduled"],
        payload["current_tasks"]["completed"],
        payload["current_tasks"]["pending"],
        payload["current_tasks"]["skipped"],
        active_days,
        round(payload["current_tasks"]["scheduled"] / active_days, 1) if active_days else "Unavailable",
    ])
    writer.writerow([])
    def _or_unavailable(value):
        return "Unavailable" if value is None else value

    writer.writerow(["Platform performance"])
    writer.writerow([
        "Platform", "Scheduled", "Completed", "Pending", "Completion rate",
        "Reach", "Impressions", "Engagement", "Engagement rate", "Spend", "Source",
    ])
    for row in payload["platforms"]:
        ext = row.get("external") or {}
        writer.writerow([
            row["name"], row["scheduled"], row["completed"], row["pending"],
            "Unavailable" if row["completion_rate"] is None else f"{row['completion_rate']}%",
            _or_unavailable(ext.get("reach")), _or_unavailable(ext.get("impressions")),
            _or_unavailable(ext.get("engagement")), _or_unavailable(ext.get("engagement_rate")),
            _or_unavailable(ext.get("spend")),
            payload["external"].get("source") if row.get("external_available") else "Not connected",
        ])
    writer.writerow([])
    writer.writerow(["Content format performance"])
    writer.writerow(["Format", "Scheduled", "Completed", "Pending", "Completion rate", "Reach", "Engagement"])
    for row in payload["formats"]:
        ext = row.get("external") or {}
        writer.writerow([
            row["name"], row["scheduled"], row["completed"], row["pending"],
            "Unavailable" if row["completion_rate"] is None else f"{row['completion_rate']}%",
            _or_unavailable(ext.get("reach")), _or_unavailable(ext.get("engagement")),
        ])
    writer.writerow([])
    writer.writerow(["Content pillars"])
    writer.writerow(["Pillar", "Ideas", "In review", "Approved", "Scheduled", "Completed"])
    for row in payload["pillars"]:
        writer.writerow([
            row["name"], row["ideas"], row["in_review"], row["approved"],
            row["scheduled"], row["completed"],
        ])
    writer.writerow([])
    writer.writerow(["Campaigns"])
    writer.writerow(["Campaign", "Start", "End", "Ideas", "Scheduled", "Completed", "Reach", "Engagement"])
    for row in payload["campaigns"]:
        ext = row.get("external") or {}
        writer.writerow([
            row["name"], row["start_date"], row["end_date"], row["ideas"],
            row["scheduled"], row["completed"],
            _or_unavailable(ext.get("reach")), _or_unavailable(ext.get("engagement")),
        ])
    writer.writerow([])
    writer.writerow(["Key insights (interpretations of workflow data)"])
    writer.writerow(["Insight", "Explanation", "Supporting data", "Recommended action"])
    for row in payload["insights"]:
        writer.writerow([row["title"], row["explanation"], row["supporting"], row["action"]])
    writer.writerow([])
    writer.writerow(["Recent content performance"])
    writer.writerow(["Title", "Platform", "Date", "Workflow status", "Quality score", "Reach", "Impressions", "Engagement"])
    for row in payload["top_content"]:
        writer.writerow([
            row["title"], row["platform"], row["task_date"], row["status"],
            "Unavailable" if row["quality_score"] is None else row["quality_score"],
            _or_unavailable(row.get("reach")), _or_unavailable(row.get("impressions")),
            _or_unavailable(row.get("engagement")),
        ])
    filename = f"metrics-org{org_id}-{filters['start_iso']}-to-{filters['end_iso']}.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------- API ----------

@app.route("/api/orgs", methods=["GET"])
def api_list_orgs():
    db = get_db()
    rows = db.execute("SELECT * FROM organizations ORDER BY name").fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/orgs", methods=["POST"])
def api_create_org():
    db = get_db()
    data = request.get_json(silent=True) or {}
    name = data.get("name", "").strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    if db.execute("SELECT id FROM organizations WHERE name = ?", (name,)).fetchone():
        return jsonify({"error": "an organization with that name already exists"}), 409
    slug = org_name_to_slug(name)
    base = slug
    i = 2
    while db.execute("SELECT id FROM organizations WHERE slug = ?", (slug,)).fetchone():
        slug = base + "-" + str(i)
        i += 1
    cur = db.execute("INSERT INTO organizations (name, slug) VALUES (?, ?)", (name, slug))
    org_id = cur.lastrowid
    seed_org(org_id, name)
    db.commit()
    return jsonify({"ok": True, "id": org_id, "name": name, "slug": slug})


@app.route("/api/orgs/<int:org_id>", methods=["POST"])
def api_update_org(org_id):
    db = get_db()
    if not db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone():
        return jsonify({"error": "not found"}), 404
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    duplicate = db.execute(
        "SELECT id FROM organizations WHERE name = ? AND id != ?", (name, org_id)
    ).fetchone()
    if duplicate:
        return jsonify({"error": "an organization with that name already exists"}), 409
    db.execute("UPDATE organizations SET name = ? WHERE id = ?", (name, org_id))
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/orgs/<int:org_id>", methods=["DELETE"])
def api_delete_org(org_id):
    db = get_db()
    if not db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone():
        return jsonify({"error": "not found"}), 404
    # Remove uploaded files for this org before dropping the rows.
    doc_paths = [
        r["file_path"]
        for r in db.execute(
            "SELECT file_path FROM company_documents WHERE org_id = ?", (org_id,)
        ).fetchall()
        if r["file_path"]
    ]
    perf_paths = [
        r["file_path"]
        for r in db.execute(
            "SELECT file_path FROM task_performance_images WHERE org_id = ?", (org_id,)
        ).fetchall()
        if r["file_path"]
    ]
    org_tables = [
        "task_performance_images",
        "task_performance_daily",
        "task_performance_entries",
        "task_boost_profiles",
        "performance_integrations",
        "content_generation_history",
        "content_idea_usage",
        "content_opportunities",
        "organization_activity_matches",
        "company_watch_topics",
        "company_content_pillars",
        "company_social_profiles",
        "company_documents",
        "company_context",
        "company_activities",
        "company_profiles",
        "generation_settings",
        "daily_tasks",
        "content_ideas",
        "weekly_plan",
        "platforms",
    ]
    try:
        for table in org_tables:
            db.execute(f"DELETE FROM {table} WHERE org_id = ?", (org_id,))
        db.execute("DELETE FROM organizations WHERE id = ?", (org_id,))
        db.commit()
    except sqlite3.DatabaseError as e:
        db.rollback()
        return jsonify({"error": f"could not delete organization: {e}"}), 500
    for path in doc_paths + perf_paths:
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            pass
    # reset session if deleted org was current
    if session.get("org_id") == org_id:
        session.pop("org_id", None)
        row = db.execute("SELECT id FROM organizations ORDER BY id LIMIT 1").fetchone()
        if row:
            session["org_id"] = row["id"]
    return jsonify({"ok": True})


@app.route("/api/orgs/switch", methods=["POST"])
def api_switch_org():
    data = request.get_json(silent=True) or {}
    org_id = data.get("org_id")
    db = get_db()
    if not db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone():
        return jsonify({"error": "not found"}), 404
    session["org_id"] = org_id
    return jsonify({"ok": True, "org_id": org_id})


def _capture_content_knowledge(db, task_id):
    """Store a completed task's content as reusable approved knowledge."""
    row = db.execute(
        """
        SELECT dt.id, dt.org_id, dt.idea_id, dt.platform_id, dt.title, dt.content,
               dt.task_date, p.name AS platform_name
        FROM daily_tasks dt
        JOIN platforms p ON p.id = dt.platform_id
        WHERE dt.id = ? AND dt.deleted = 0
        """,
        (task_id,),
    ).fetchone()
    if not row:
        return False
    text = (row["content"] or "").strip() or (row["title"] or "").strip()
    if not text:
        return False
    idea_title = ""
    tags = ""
    if row["idea_id"]:
        idea = db.execute(
            "SELECT title, tags FROM content_ideas WHERE id = ? AND org_id = ?",
            (row["idea_id"], row["org_id"]),
        ).fetchone()
        if idea:
            idea_title = idea["title"] or ""
            tags = idea["tags"] or ""
    title = (row["title"] or idea_title or "").strip()[:200]
    content_hash = hashlib.sha256(
        ((row["org_id"] or 0), text.lower(), title.lower()).__str__().encode("utf-8")
    ).hexdigest()
    metadata = json.dumps({
        "task_id": row["id"],
        "task_date": row["task_date"] or "",
        "platform": row["platform_name"] or "",
    })
    db.execute(
        """
        INSERT INTO content_knowledge
            (org_id, task_id, idea_id, platform_id, title, platform, content,
             content_hash, tags, metadata, source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'approved_content')
        ON CONFLICT(org_id, content_hash) DO UPDATE SET
            title = excluded.title,
            content = excluded.content,
            tags = excluded.tags,
            metadata = excluded.metadata,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            row["org_id"], row["id"], row["idea_id"], row["platform_id"],
            title, row["platform_name"] or "", text, content_hash, tags, metadata,
        ),
    )
    db.commit()
    return True


@app.route("/api/toggle/<int:task_id>", methods=["POST"])
def toggle_task(task_id):
    db = get_db()
    task = db.execute("SELECT status, org_id FROM daily_tasks WHERE id = ? AND deleted = 0", (task_id,)).fetchone()
    if not task:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(task["org_id"])
    if err:
        return err
    new_status = "done" if task["status"] != "done" else "pending"
    db.execute("UPDATE daily_tasks SET status = ? WHERE id = ?", (new_status, task_id))
    if new_status == "done":
        try:
            _capture_content_knowledge(db, task_id)
        except Exception:  # noqa: BLE001 - completion must not fail on capture
            db.rollback()
    db.commit()
    return jsonify({"status": new_status, "org_id": task["org_id"]})


@app.route("/api/tasks", methods=["GET"])
def api_tasks_for_date():
    db = get_db()
    org_id = session.get("org_id")
    if not org_id:
        return jsonify({"error": "no organization selected"}), 400
    try:
        task_date = parse_iso_date(request.args.get("date"), "date").isoformat()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    rows = db.execute(
        """
        SELECT dt.id, p.name AS platform,
               COALESCE(NULLIF(dt.best_time, ''), p.best_time) AS best_time
        FROM daily_tasks dt
        JOIN platforms p ON p.id = dt.platform_id
        WHERE dt.org_id = ? AND dt.task_date = ? AND dt.deleted = 0
        ORDER BY best_time
        """,
        (org_id, task_date),
    ).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/tasks", methods=["POST"])
def create_task():
    db = get_db()
    data = request.get_json(silent=True) or {}
    org_id = session.get("org_id") or data.get("org_id")
    platform_id = data.get("platform_id")
    if not org_id or not platform_id:
        return jsonify({"error": "org_id and platform_id required"}), 400
    raw_date = data.get("task_date")
    try:
        platform_id = int(platform_id)
        task_date = None if raw_date in (None, "") else parse_iso_date(raw_date, "task_date").isoformat()
    except (ValueError, TypeError):
        return jsonify({"error": "task_date must be a valid YYYY-MM-DD date"}), 400
    p = db.execute(
        "SELECT * FROM platforms WHERE id = ? AND org_id = ?", (platform_id, org_id)
    ).fetchone()
    if not p:
        return jsonify({"error": "platform not found"}), 404
    title = (data.get("title") or "").strip()
    content = data.get("content")
    if content is None:
        content = p["default_content"] or ""
    exists = None
    if task_date is not None:
        exists = db.execute(
            "SELECT id, deleted FROM daily_tasks WHERE org_id = ? AND task_date = ? AND platform_id = ?",
            (org_id, task_date, platform_id),
        ).fetchone()
    if exists and exists["deleted"]:
        # Un-delete the existing task instead of inserting new
        db.execute(
            "UPDATE daily_tasks SET deleted = 0, status = 'pending', title = ?, content = ? WHERE id = ?",
            (title, content, exists["id"]),
        )
        db.commit()
        return jsonify({"ok": True, "id": exists["id"]})
    if exists:
        return jsonify({"error": "task already exists", "id": exists["id"]}), 409
    cur = db.execute(
        "INSERT INTO daily_tasks (org_id, task_date, platform_id, status, title, content) VALUES (?, ?, ?, 'pending', ?, ?)",
        (org_id, task_date, platform_id, title, content),
    )
    db.commit()
    return jsonify({"ok": True, "id": cur.lastrowid})


@app.route("/api/task/<int:task_id>", methods=["DELETE"])
def delete_task(task_id):
    db = get_db()
    task = db.execute("SELECT org_id FROM daily_tasks WHERE id = ? AND deleted = 0", (task_id,)).fetchone()
    if not task:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(task["org_id"])
    if err:
        return err
    db.execute("UPDATE daily_tasks SET deleted = 1 WHERE id = ?", (task_id,))
    db.commit()
    return jsonify({"ok": True, "org_id": task["org_id"]})


@app.route("/api/task/<int:task_id>", methods=["GET", "POST"])
def update_task(task_id):
    db = get_db()
    if request.method == "GET":
        r = db.execute(
            """
            SELECT dt.id, dt.org_id, dt.task_date, dt.status, dt.title, dt.content, dt.link, dt.notes,
                   dt.created_at, p.id AS platform_id, p.name, p.format,
                   COALESCE(NULLIF(dt.best_time, ''), p.best_time) AS best_time, p.tier
            FROM daily_tasks dt
            JOIN platforms p ON p.id = dt.platform_id
            WHERE dt.id = ? AND dt.deleted = 0
            """,
            (task_id,),
        ).fetchone()
        if not r:
            return jsonify({"error": "not found"}), 404
        err = require_org_access(r["org_id"])
        if err:
            return err
        payload = dict(r)
        payload.pop("org_id", None)
        return jsonify(payload)
    data = request.get_json(silent=True) or {}
    exists = db.execute(
        "SELECT id, org_id, task_date, platform_id, status FROM daily_tasks WHERE id = ? AND deleted = 0",
        (task_id,),
    ).fetchone()
    if not exists:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(exists["org_id"])
    if err:
        return err
    if "status" in data and data["status"] not in ("pending", "done", "skip"):
        return jsonify({"error": "invalid status"}), 400

    target_date = exists["task_date"]
    if "task_date" in data:
        raw_date = data.get("task_date")
        if raw_date in (None, ""):
            target_date = None
        else:
            try:
                target_date = parse_iso_date(raw_date, "task_date").isoformat()
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
        data["task_date"] = target_date

    if (
        target_date is not None
        and target_date < date.today().isoformat()
        and target_date != exists["task_date"]
    ):
        return jsonify({"error": "tasks cannot be moved to past dates"}), 409

    target_platform_id = exists["platform_id"]
    if "platform_id" in data:
        try:
            target_platform_id = int(data.get("platform_id"))
        except (TypeError, ValueError):
            return jsonify({"error": "invalid platform_id"}), 400
        target_platform = db.execute(
            "SELECT id, best_time FROM platforms WHERE id = ? AND org_id = ?",
            (target_platform_id, exists["org_id"]),
        ).fetchone()
        if not target_platform:
            return jsonify({"error": "invalid platform"}), 400
        target_platform_default = target_platform["best_time"] or ""
        data["platform_id"] = target_platform_id
    else:
        target_platform = db.execute(
            "SELECT best_time FROM platforms WHERE id = ?", (exists["platform_id"],)
        ).fetchone()
        target_platform_default = (target_platform["best_time"] if target_platform else "") or ""

    source = db.execute(
        """
        SELECT dt.platform_id, dt.best_time AS task_time,
               COALESCE(NULLIF(dt.best_time, ''), p.best_time) AS effective_time
        FROM daily_tasks dt
        JOIN platforms p ON p.id = dt.platform_id
        WHERE dt.id = ?
        """,
        (task_id,),
    ).fetchone()
    source_platform = db.execute(
        "SELECT best_time FROM platforms WHERE id = ?", (source["platform_id"],)
    ).fetchone() if source else None
    source_default = (source_platform["best_time"] if source_platform else "") or ""

    date_changed = target_date != exists["task_date"]
    platform_changed = target_platform_id != exists["platform_id"]

    deleted_target_id = None
    if target_date is not None and (date_changed or platform_changed):
        target = db.execute(
            "SELECT id, deleted FROM daily_tasks WHERE org_id = ? AND task_date = ? AND platform_id = ?",
            (exists["org_id"], target_date, target_platform_id),
        ).fetchone()
        if target and not target["deleted"]:
            return jsonify({
                "error": "a task for this platform already exists on that date",
                "conflict": "platform",
            }), 409
        if target and target["deleted"]:
            deleted_target_id = target["id"]

    if "best_time" in data:
        value = (data.get("best_time") or "").strip()
        if value and not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", value):
            return jsonify({"error": "best_time must be a valid HH:MM time"}), 400
        data["best_time"] = value

    candidate_time = None
    if target_date is not None:
        if "best_time" in data:
            if platform_changed:
                candidate_time = data["best_time"] or (source["task_time"] if source and source["task_time"] else target_platform_default)
            else:
                candidate_time = data["best_time"] or source_default
        elif platform_changed:
            candidate_time = (source["task_time"] if source and source["task_time"] else target_platform_default)
        elif date_changed:
            candidate_time = (source["effective_time"] if source else "") or ""

    if target_date is not None and candidate_time:
        conflict = db.execute(
            """
            SELECT dt.id, p.name
            FROM daily_tasks dt
            JOIN platforms p ON p.id = dt.platform_id
            WHERE dt.org_id = ? AND dt.task_date = ? AND dt.deleted = 0 AND dt.id != ?
              AND COALESCE(NULLIF(dt.best_time, ''), p.best_time) = ?
            LIMIT 1
            """,
            (exists["org_id"], target_date, task_id, candidate_time),
        ).fetchone()
        if conflict:
            return jsonify({
                "error": f"that time is already used by {conflict['name']} on that day",
            }), 409

    if deleted_target_id is not None:
        db.execute("DELETE FROM daily_tasks WHERE id = ?", (deleted_target_id,))

    fields = []
    vals = []
    for f in ("status", "title", "content", "link", "notes", "best_time", "task_date", "platform_id"):
        if f in data:
            fields.append(f + " = ?")
            vals.append(data[f])
    if not fields:
        return jsonify({"error": "no fields"}), 400
    vals.append(task_id)
    db.execute(f"UPDATE daily_tasks SET {', '.join(fields)} WHERE id = ?", vals)
    if data.get("status") == "done" and exists["status"] != "done":
        try:
            _capture_content_knowledge(db, task_id)
        except Exception:  # noqa: BLE001 - completion must not fail on capture
            pass
    db.commit()
    return jsonify({"ok": True})


IDEA_STATUSES = ("idea", "in-progress", "approved", "scheduled", "published", "archived")
IDEA_WRITABLE_FIELDS = (
    "title", "description", "concept", "content_angle", "objective", "pillar", "status",
    "priority", "platform_id", "format", "target_audience", "campaign", "tags",
    "target_date", "notes", "review_notes", "published_date", "source_date",
    "source_kind", "source_id", "source_title", "source_name", "source_url",
    "intelligence_match_id",
)


def _idea_metrics(idea_rows):
    counts = {key: 0 for key in IDEA_STATUSES}
    for row in idea_rows:
        status = row.get("status") or "idea"
        counts[status] = counts.get(status, 0) + 1
    return {
        "total": len(idea_rows),
        "ideas": counts.get("idea", 0),
        "in_review": counts.get("in-progress", 0),
        "approved": counts.get("approved", 0),
        "scheduled": counts.get("scheduled", 0) + counts.get("published", 0),
        "archived": counts.get("archived", 0),
        "published": counts.get("published", 0),
        "linked": sum(1 for row in idea_rows if row.get("converted_task_id")),
    }


def _idea_query(db, org_id, idea_id=None):
    sql = """
        SELECT ci.*, p.name AS platform_name,
               COALESCE(t.linked_count, 0) AS linked_task_count
        FROM content_ideas ci
        LEFT JOIN platforms p ON p.id = ci.platform_id
        LEFT JOIN (
            SELECT idea_id, COUNT(*) AS linked_count
            FROM daily_tasks WHERE deleted = 0
            GROUP BY idea_id
        ) t ON t.idea_id = ci.id
        WHERE ci.org_id = ?
    """
    params = [org_id]
    if idea_id is not None:
        sql += " AND ci.id = ?"
        params.append(idea_id)
    sql += " ORDER BY ci.created_at DESC, ci.id DESC"
    return db.execute(sql, params).fetchall()


def _idea_row(db, org_id, idea_id):
    rows = _idea_query(db, org_id, idea_id)
    return dict(rows[0]) if rows else None


def _validate_platform(db, org_id, platform_id):
    if platform_id in (None, ""):
        return None, None
    try:
        platform_id = int(platform_id)
    except (TypeError, ValueError):
        return None, (jsonify({"error": "invalid platform_id"}), 400)
    row = db.execute(
        "SELECT id, name FROM platforms WHERE id = ? AND org_id = ?", (platform_id, org_id)
    ).fetchone()
    if not row:
        return None, (jsonify({"error": "invalid platform"}), 400)
    return platform_id, None


def _idea_suggestions(org_id, limit=5):
    """Build grounded idea drafts from the organization's real knowledge signals."""
    db = get_db()
    profile = db.execute("SELECT * FROM company_profiles WHERE org_id = ?", (org_id,)).fetchone()
    profile = dict(profile) if profile else {}
    org = db.execute("SELECT name FROM organizations WHERE id = ?", (org_id,)).fetchone()
    company = profile.get("company_name") or (org["name"] if org else "the organization")
    audience = profile.get("target_audience") or "your audience"
    industry = profile.get("industry") or "your industry"
    existing_titles = {
        " ".join((row["title"] or "").lower().split())
        for row in db.execute("SELECT title FROM content_ideas WHERE org_id = ?", (org_id,))
    }
    seen = set(existing_titles)
    suggestions = []

    def add(title, description, angle, pillar, priority, source):
        key = " ".join((title or "").lower().split())
        if not key or key in seen or len(suggestions) >= limit:
            return
        seen.add(key)
        suggestions.append({
            "title": title.strip(),
            "description": description.strip(),
            "content_angle": angle.strip(),
            "pillar": pillar,
            "priority": priority,
            "source_kind": source.get("kind", "generated"),
            "source_id": source.get("id"),
            "source_title": source.get("title", ""),
            "source_name": source.get("name", ""),
            "source_url": source.get("url", ""),
            "intelligence_match_id": source.get("match_id"),
        })

    matches = db.execute(
        """
        SELECT m.id AS match_id, m.relevance_score, m.impact_type, m.matched_keywords,
               ga.title, ga.description, ga.category, ga.source_name, ga.source_url
        FROM organization_activity_matches m
        JOIN global_activities ga ON ga.id = m.activity_id
        WHERE m.org_id = ? AND ga.status = 'active'
          AND COALESCE(m.dismissed_at, '') = ''
          AND m.content_idea_id IS NULL
          AND m.relevance_level IN ('high', 'medium')
        ORDER BY m.relevance_score DESC, ga.published_at DESC
        LIMIT 12
        """,
        (org_id,),
    ).fetchall()
    for match in matches:
        subject = (match["title"] or "").strip()
        if not subject:
            continue
        score = match["relevance_score"] or 0
        priority = "high" if score >= 70 else "medium"
        category = (match["category"] or "industry development").replace("_", " ")
        description = (match["description"] or subject)[:260]
        add(
            f"{subject[:105]}: what it means for {audience}",
            description,
            f"Explain the {category} development, translate it into a concrete implication for {audience}, and close with a practical next step.",
            match["impact_type"] or "industry insight",
            priority,
            {
                "kind": "intelligence", "id": match["match_id"], "match_id": match["match_id"],
                "title": subject, "name": match["source_name"] or "Intelligence",
                "url": match["source_url"] or "",
            },
        )

    topics = db.execute(
        "SELECT * FROM company_watch_topics WHERE org_id = ? AND active = 1 ORDER BY priority DESC, topic",
        (org_id,),
    ).fetchall()
    for topic in topics:
        name = (topic["topic"] or "").strip()
        if not name:
            continue
        add(
            f"Practical guide: How {name} is changing {industry}",
            f"A useful, concrete guide for {audience}, grounded in {company}'s perspective on {name}.",
            f"Open with the current shift around {name}, show three practical implications, and end with the action {audience} should take now.",
            topic["category"] or "Industry watch",
            topic["priority"] or "medium",
            {"kind": "watch_topic", "id": topic["id"], "title": name, "name": "Watch topic"},
        )
        add(
            f"Myth vs. reality: {name} for {audience}",
            f"Challenge common assumptions about {name} and replace them with a clear, experience-led point of view.",
            f"Contrast the popular assumption with what {company} sees in practice, then give a simple decision framework.",
            topic["category"] or "Industry watch",
            "medium",
            {"kind": "watch_topic", "id": topic["id"], "title": name, "name": "Watch topic"},
        )
        if len(suggestions) >= limit:
            break

    contexts = db.execute(
        "SELECT * FROM company_context WHERE org_id = ? AND status = 'active' ORDER BY priority DESC, created_at DESC LIMIT 5",
        (org_id,),
    ).fetchall()
    for context in contexts:
        title = (context["title"] or "").strip()
        if not title:
            continue
        add(
            f"Behind the work: {title}",
            (context["description"] or f"A first-person look at {title}.")[:260],
            "Show the decision, the trade-offs, and the result. Keep it specific enough to be useful to the audience.",
            context["category"] or "Build in public",
            context["priority"] or "medium",
            {"kind": "company_context", "id": context["id"], "title": title, "name": "Company context"},
        )

    activities = db.execute(
        """
        SELECT * FROM company_activities
        WHERE org_id = ? AND shareable = 1 AND status IN ('upcoming', 'active')
        ORDER BY priority DESC, created_at DESC LIMIT 4
        """,
        (org_id,),
    ).fetchall()
    for activity in activities:
        title = (activity["title"] or "").strip()
        if not title:
            continue
        add(
            f"Spotlight: {title}",
            (activity["description"] or f"The story behind {title}.")[:260],
            "Turn the activity into a short narrative: what happened, why it matters, and what the audience can learn from it.",
            activity["activity_type"] or "Company update",
            activity["priority"] or "medium",
            {"kind": "company_activity", "id": activity["id"], "title": title, "name": "Company activity"},
        )

    if not suggestions:
        products = profile.get("products") or profile.get("services") or "what we do"
        add(
            f"Lessons from {products}",
            f"A practical point of view from {company} for {audience}.",
            "Pick one concrete lesson, explain the context, and give the audience a next step they can use today.",
            "Expertise",
            "medium",
            {"kind": "profile", "title": company, "name": "Company profile"},
        )

    try:
        llm_ideas, _info = llm_writer.suggest_ideas(
            db, org_id, profile, company, audience, industry, seen, max(1, limit // 2)
        )
        for idea in reversed(llm_ideas):
            key = " ".join((idea.get("title") or "").lower().split())
            if not key or key in seen:
                continue
            seen.add(key)
            suggestions.insert(0, idea)
    except Exception:  # noqa: BLE001 - AI suggestions are optional
        pass
    return suggestions[:limit]

@app.route("/api/ideas", methods=["GET"])
def api_list_ideas():
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"error": "no organization selected"}), 400
    err = require_org_access(org_id)
    if err:
        return err
    db = get_db()
    status = (request.args.get("status") or "").strip()
    pillar = (request.args.get("pillar") or "").strip()
    priority = (request.args.get("priority") or "").strip()
    source = (request.args.get("source") or "").strip()
    search = (request.args.get("q") or "").strip()
    sort = request.args.get("sort") or "newest"
    sql = """
        SELECT ci.*, p.name AS platform_name
        FROM content_ideas ci
        LEFT JOIN platforms p ON p.id = ci.platform_id
        WHERE ci.org_id = ?
    """
    params = [org_id]
    if status and status in IDEA_STATUSES:
        sql += " AND ci.status = ?"
        params.append(status)
    if pillar:
        sql += " AND ci.pillar = ?"
        params.append(pillar)
    if priority:
        sql += " AND ci.priority = ?"
        params.append(priority)
    if source:
        sql += " AND ci.source_kind = ?"
        params.append(source)
    if search:
        like = f"%{search.lower()}%"
        sql += " AND (LOWER(ci.title) LIKE ? OR LOWER(COALESCE(ci.description, '')) LIKE ? OR LOWER(COALESCE(ci.tags, '')) LIKE ?)"
        params.extend([like, like, like])
    order_map = {
        "newest": "ci.created_at DESC, ci.id DESC",
        "oldest": "ci.created_at ASC, ci.id ASC",
        "priority": "CASE ci.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, ci.created_at DESC",
        "target_date": "CASE WHEN COALESCE(ci.target_date, '') = '' THEN 1 ELSE 0 END, ci.target_date ASC, ci.created_at DESC",
        "title": "ci.title COLLATE NOCASE ASC",
    }
    sql += " ORDER BY " + order_map.get(sort, order_map["newest"])
    rows = [dict(r) for r in db.execute(sql, params).fetchall()]
    all_rows = [dict(r) for r in _idea_query(db, org_id)]
    pillars = sorted({row["pillar"] for row in all_rows if row.get("pillar")})
    platforms = db.execute(
        "SELECT id, name, format, tier FROM platforms WHERE org_id = ? AND active = 1 ORDER BY tier, name",
        (org_id,),
    ).fetchall()
    return jsonify({
        "ok": True,
        "ideas": rows,
        "metrics": _idea_metrics(all_rows),
        "pillars": pillars,
        "platforms": [dict(r) for r in platforms],
    })


@app.route("/api/ideas/<int:idea_id>", methods=["GET"])
def api_get_idea(idea_id):
    db = get_db()
    owner = db.execute("SELECT org_id FROM content_ideas WHERE id = ?", (idea_id,)).fetchone()
    if not owner:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(owner["org_id"])
    if err:
        return err
    return jsonify({"ok": True, "idea": _idea_row(db, owner["org_id"], idea_id)})


@app.route("/api/ideas/generate", methods=["POST"])
def api_generate_ideas():
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"error": "no organization selected"}), 400
    err = require_org_access(org_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    try:
        limit = max(1, min(int(data.get("limit", 5)), 8))
    except (TypeError, ValueError):
        limit = 5
    return jsonify({"ok": True, "suggestions": _idea_suggestions(org_id, limit)})


@app.route("/api/ideas", methods=["POST"])
def add_idea():
    db = get_db()
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"error": "no organization selected"}), 400
    err = require_org_access(org_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    if not title:
        return jsonify({"error": "title required"}), 400
    status = data.get("status") or "idea"
    if status not in IDEA_STATUSES:
        return jsonify({"error": "invalid status"}), 400
    platform_id, platform_err = _validate_platform(db, org_id, data.get("platform_id"))
    if platform_err:
        return platform_err
    values = {field: data.get(field) for field in IDEA_WRITABLE_FIELDS if field in data}
    values["title"] = title
    values["status"] = status
    values["platform_id"] = platform_id
    values.setdefault("source_date", date.today().isoformat())
    values["source_kind"] = values.get("source_kind") or "manual"
    values["updated_at"] = datetime.utcnow().isoformat()
    if status == "approved":
        values["approved_at"] = values["updated_at"]
    columns = ", ".join(["org_id"] + list(values.keys()))
    placeholders = ", ".join(["?"] * (len(values) + 1))
    cur = db.execute(
        f"INSERT INTO content_ideas ({columns}) VALUES ({placeholders})",
        [org_id] + list(values.values()),
    )
    db.commit()
    return jsonify({"ok": True, "idea": _idea_row(db, org_id, cur.lastrowid)})


@app.route("/api/ideas/<int:idea_id>", methods=["POST"])
def update_idea(idea_id):
    db = get_db()
    owner = db.execute("SELECT * FROM content_ideas WHERE id = ?", (idea_id,)).fetchone()
    if not owner:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(owner["org_id"])
    if err:
        return err
    data = request.get_json(silent=True) or {}
    if "status" in data and data["status"] not in IDEA_STATUSES:
        return jsonify({"error": "invalid status"}), 400
    if "platform_id" in data:
        platform_id, platform_err = _validate_platform(db, owner["org_id"], data.get("platform_id"))
        if platform_err:
            return platform_err
        data["platform_id"] = platform_id
    fields = []
    vals = []
    for field in IDEA_WRITABLE_FIELDS:
        if field in data:
            fields.append(field + " = ?")
            vals.append(data.get(field))
    if not fields:
        return jsonify({"error": "no fields"}), 400
    now = datetime.utcnow().isoformat()
    if data.get("status") == "approved" and not owner["approved_at"]:
        fields.append("approved_at = ?")
        vals.append(now)
    fields.append("updated_at = ?")
    vals.append(now)
    vals.append(idea_id)
    db.execute(f"UPDATE content_ideas SET {', '.join(fields)} WHERE id = ?", vals)
    db.commit()
    return jsonify({"ok": True, "idea": _idea_row(db, owner["org_id"], idea_id)})


@app.route("/api/ideas/<int:idea_id>/create-content", methods=["POST"])
def api_create_content_from_idea(idea_id):
    db = get_db()
    idea = db.execute("SELECT * FROM content_ideas WHERE id = ?", (idea_id,)).fetchone()
    if not idea:
        return jsonify({"error": "not found"}), 404
    org_id = idea["org_id"]
    err = require_org_access(org_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    platform_id, platform_err = _validate_platform(db, org_id, data.get("platform_id") or idea["platform_id"])
    if platform_err:
        return platform_err
    if not platform_id:
        return jsonify({"error": "platform_id required"}), 400
    task_date = None
    if data.get("task_date"):
        try:
            task_date = parse_iso_date(data.get("task_date"), "task_date").isoformat()
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
    best_time = (data.get("best_time") or "").strip()
    if best_time and not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", best_time):
        return jsonify({"error": "best_time must be a valid HH:MM time"}), 400
    title = (data.get("title") or idea["title"] or "").strip()
    if not title:
        return jsonify({"error": "title required"}), 400
    body = data.get("content")
    if body is None:
        body = idea["description"] or idea["concept"] or ""
        if idea["content_angle"]:
            body = (body + "\n\nAngle: " + idea["content_angle"]).strip()
    notes = data.get("notes")
    if notes is None:
        notes_parts = [idea["notes"] or "", idea["objective"] or "", idea["tags"] or ""]
        notes = " | ".join(part for part in notes_parts if part)

    task_id = None
    existing = None
    if task_date:
        existing = db.execute(
            "SELECT * FROM daily_tasks WHERE org_id = ? AND task_date = ? AND platform_id = ?",
            (org_id, task_date, platform_id),
        ).fetchone()
    if existing and not existing["deleted"]:
        if existing["idea_id"] == idea_id:
            return jsonify({"ok": True, "already": True, "task_id": existing["id"], "idea": _idea_row(db, org_id, idea_id)})
        return jsonify({
            "error": "a task already exists for this platform and date",
            "conflict": "platform", "task_id": existing["id"],
        }), 409
    now = datetime.utcnow().isoformat()
    if existing and existing["deleted"]:
        task_id = existing["id"]
        db.execute(
            """
            UPDATE daily_tasks
            SET deleted = 0, idea_id = ?, status = 'pending', title = ?, content = ?,
                notes = ?, best_time = ?
            WHERE id = ?
            """,
            (idea_id, title, body, notes, best_time, task_id),
        )
    else:
        cur = db.execute(
            """
            INSERT INTO daily_tasks
            (org_id, task_date, platform_id, idea_id, status, title, content, notes, best_time)
            VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?)
            """,
            (org_id, task_date, platform_id, idea_id, title, body, notes, best_time),
        )
        task_id = cur.lastrowid
    next_status = "scheduled" if task_date else (idea["status"] if idea["status"] == "scheduled" else "approved")
    db.execute(
        """
        UPDATE content_ideas
        SET status = ?, platform_id = ?, target_date = ?, converted_task_id = ?, updated_at = ?
        WHERE id = ?
        """,
        (next_status, platform_id, task_date or (idea["target_date"] or ""), task_id, now, idea_id),
    )
    db.execute(
        "INSERT INTO content_idea_usage (org_id, idea_id, task_id, task_date, platform_id, used_at) VALUES (?, ?, ?, ?, ?, ?)",
        (org_id, idea_id, task_id, task_date, platform_id, now),
    )
    db.commit()
    return jsonify({"ok": True, "task_id": task_id, "idea": _idea_row(db, org_id, idea_id)})


@app.route("/api/ideas/generate-package", methods=["POST"])
def api_generate_idea_package():
    """Build a preview package of platform-specific content for selected ideas."""
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"error": "no organization selected"}), 400
    data = request.get_json(silent=True) or {}
    raw_ids = data.get("idea_ids")
    if raw_ids is None and data.get("idea_id") is not None:
        raw_ids = [data.get("idea_id")]
    if not isinstance(raw_ids, list) or not raw_ids:
        return jsonify({"error": "idea_ids is required"}), 400
    try:
        idea_ids = [int(value) for value in raw_ids]
    except (TypeError, ValueError):
        return jsonify({"error": "idea_ids must be integers"}), 400
    platform_ids = data.get("platform_ids")
    if platform_ids:
        if not isinstance(platform_ids, list):
            return jsonify({"error": "platform_ids must be a list"}), 400
        try:
            platform_ids = [int(value) for value in platform_ids]
        except (TypeError, ValueError):
            return jsonify({"error": "platform_ids must be integers"}), 400
    else:
        platform_ids = None
    try:
        max_per_day = int(data.get("max_per_day") or 1)
    except (TypeError, ValueError):
        max_per_day = 1
    try:
        max_platforms = int(data.get("max_platforms_per_idea") or 6)
    except (TypeError, ValueError):
        max_platforms = 6
    db = get_db()
    result = generate_package(
        db, org_id, idea_ids, platform_ids,
        start=(data.get("start") or "").strip() or None,
        end=(data.get("end") or "").strip() or None,
        max_per_day=max_per_day,
        max_platforms_per_idea=max(1, min(12, max_platforms)),
        seed=data.get("seed"),
        group_id=(data.get("group_id") or "").strip() or None,
    )
    return jsonify(result)


@app.route("/api/ideas/generate-piece", methods=["POST"])
def api_generate_idea_piece():
    """Regenerate a single platform piece without scheduling it."""
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"error": "no organization selected"}), 400
    data = request.get_json(silent=True) or {}
    try:
        idea_id = int(data.get("idea_id"))
        platform_id = int(data.get("platform_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "idea_id and platform_id are required"}), 400
    variant = data.get("variant")
    if variant is not None:
        try:
            variant = int(variant)
        except (TypeError, ValueError):
            variant = None
    piece = generate_piece(
        get_db(), org_id, idea_id, platform_id,
        variant=variant,
        content_group=(data.get("content_group") or "").strip() or None,
    )
    if not piece:
        return jsonify({"error": "idea or platform not found"}), 404
    return jsonify({"ok": True, "piece": piece})


@app.route("/api/ideas/insert-package", methods=["POST"])
def api_insert_idea_package():
    """Insert approved preview pieces into the existing content calendar."""
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"error": "no organization selected"}), 400
    data = request.get_json(silent=True) or {}
    pieces = data.get("pieces")
    if not isinstance(pieces, list) or not pieces:
        return jsonify({"error": "pieces is required"}), 400
    group_id = (data.get("group_id") or "").strip() or secrets.token_hex(16)
    try:
        max_per_day = int(data.get("max_per_day") or 1)
    except (TypeError, ValueError):
        max_per_day = 1
    auto_reschedule = data.get("auto_reschedule", True)
    if isinstance(auto_reschedule, str):
        auto_reschedule = auto_reschedule.strip().lower() not in ("", "0", "false", "no", "off")
    result = insert_package(
        get_db(), org_id, group_id, pieces,
        window_end=(data.get("window_end") or data.get("end") or "").strip() or None,
        max_per_day=max_per_day,
        auto_reschedule=bool(auto_reschedule),
        extend_days=data.get("extend_days"),
    )
    return jsonify(result)


@app.route("/api/platforms/<int:pid>/toggle", methods=["POST"])
def toggle_platform(pid):
    db = get_db()
    p = db.execute("SELECT active, org_id FROM platforms WHERE id = ?", (pid,)).fetchone()
    if not p:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(p["org_id"])
    if err:
        return err
    new_active = 0 if p["active"] else 1
    db.execute("UPDATE platforms SET active = ? WHERE id = ?", (new_active, pid))
    db.commit()
    return jsonify({"active": new_active, "org_id": p["org_id"]})


@app.route("/api/platforms/<int:pid>/template", methods=["POST"])
def update_template(pid):
    db = get_db()
    owner = db.execute("SELECT org_id FROM platforms WHERE id = ?", (pid,)).fetchone()
    if not owner:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(owner["org_id"])
    if err:
        return err
    data = request.get_json(silent=True) or {}
    content = data.get("default_content", "")
    db.execute("UPDATE platforms SET default_content = ? WHERE id = ?", (content, pid))
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/orgs/<int:org_id>/platforms", methods=["GET"])
def api_list_org_platforms(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    rows = db.execute(
        "SELECT * FROM platforms WHERE org_id = ? ORDER BY tier, name",
        (org_id,),
    ).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/generate-week", methods=["POST"])
def generate_week():
    org_id = get_current_org_id()
    data = request.get_json(silent=True) or {}
    try:
        start = parse_iso_date(data.get("start") or date.today().isoformat(), "start").isoformat()
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    cur = date.fromisoformat(start)
    for _ in range(7):
        ensure_tasks_for_date(org_id, cur.isoformat())
        cur += timedelta(days=1)
    db = get_db()
    end_date = (cur - timedelta(days=1)).isoformat()
    count = db.execute(
        "SELECT COUNT(*) AS c FROM daily_tasks WHERE org_id = ? AND task_date BETWEEN ? AND ? AND deleted = 0",
        (org_id, start, end_date),
    ).fetchone()["c"]
    return jsonify({"ok": True, "start": start, "tasks": count})


@app.route("/api/weekly-plan", methods=["GET"])
def get_weekly_plan():
    org_id = get_current_org_id()
    db = get_db()
    rows = db.execute(
        "SELECT * FROM weekly_plan WHERE org_id = ? ORDER BY id",
        (org_id,),
    ).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/weekly-plan/<int:pid>", methods=["POST"])
def update_weekly_plan(pid):
    db = get_db()
    data = request.get_json(silent=True) or {}
    fields = []
    vals = []
    for f in ("core_idea", "tier1_outputs", "tier2_outputs", "status", "notes"):
        if f in data:
            fields.append(f + " = ?")
            vals.append(data[f])
    if not fields:
        return jsonify({"error": "no fields"}), 400
    vals.append(pid)
    db.execute(f"UPDATE weekly_plan SET {', '.join(fields)} WHERE id = ?", vals)
    db.commit()
    return jsonify({"ok": True})


# ============================================================
# Phase 2: Company Knowledge Base APIs
# ============================================================

def _org_exists(org_id):
    return get_db().execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone() is not None


def _org_or_404(org_id):
    """Validate that the org exists and is the currently selected org."""
    if not _org_exists(org_id):
        return jsonify({"error": "organization not found"}), 404
    return require_org_access(org_id)


# ---------- Company Profile ----------
@app.route("/api/orgs/<int:org_id>/profile", methods=["GET"])
def api_get_profile(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    row = db.execute("SELECT * FROM company_profiles WHERE org_id = ?", (org_id,)).fetchone()
    if not row:
        return jsonify({"ok": True, "profile": None})
    return jsonify({"ok": True, "profile": dict(row)})


@app.route("/api/orgs/<int:org_id>/profile", methods=["POST"])
def api_save_profile(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    data = request.get_json(silent=True) or {}
    fields = [
        "company_name", "company_description", "industry", "sub_industry", "country", "city",
        "website", "products", "services", "target_audience", "customer_demographics",
        "unique_selling_points", "brand_positioning", "brand_voice", "communication_style",
        "marketing_objectives", "business_objectives", "competitors", "industry_keywords",
        "keywords_to_avoid", "preferred_language", "operating_region", "contact_email",
        "contact_phone", "brand_primary_color", "brand_secondary_color", "brand_accent_color",
        "preferred_terminology", "brand_guidelines", "brand_logo_url", "notes",
    ]
    updates = {f: data[f] for f in fields if f in data}
    if not updates:
        return jsonify({"error": "no fields"}), 400
    updates["updated_at"] = datetime.utcnow().isoformat()
    existing = db.execute("SELECT id FROM company_profiles WHERE org_id = ?", (org_id,)).fetchone()
    if existing:
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [org_id]
        db.execute(f"UPDATE company_profiles SET {set_clause} WHERE org_id = ?", vals)
    else:
        cols = ", ".join(updates.keys()) + ", org_id"
        placeholders = ", ".join(["?"] * (len(updates) + 1))
        vals = list(updates.values()) + [org_id]
        db.execute(f"INSERT INTO company_profiles ({cols}) VALUES ({placeholders})", vals)
    db.commit()
    return jsonify({"ok": True})


# ---------- Company Context ----------
@app.route("/api/orgs/<int:org_id>/context", methods=["GET"])
def api_list_context(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    rows = db.execute(
        "SELECT * FROM company_context WHERE org_id = ? ORDER BY created_at DESC",
        (org_id,),
    ).fetchall()
    return jsonify({"ok": True, "context": [dict(r) for r in rows]})


@app.route("/api/orgs/<int:org_id>/context", methods=["POST"])
def api_create_context(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    if not title:
        return jsonify({"error": "title required"}), 400
    now = datetime.utcnow().isoformat()
    db.execute(
        """
        INSERT INTO company_context
        (org_id, title, description, category, start_date, end_date, status, priority, source, notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            org_id, title, data.get("description", ""), data.get("category", ""),
            data.get("start_date", ""), data.get("end_date", ""), data.get("status", "active"),
            data.get("priority", "medium"), data.get("source", ""), data.get("notes", ""),
            now, now,
        ),
    )
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/context/<int:context_id>", methods=["PUT"])
def api_update_context(context_id):
    db = get_db()
    row = db.execute("SELECT org_id FROM company_context WHERE id = ?", (context_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    data = request.get_json(silent=True) or {}
    fields = [
        "title", "description", "category", "start_date", "end_date", "status",
        "priority", "source", "notes",
    ]
    updates = {f: data[f] for f in fields if f in data}
    if not updates:
        return jsonify({"error": "no fields"}), 400
    updates["updated_at"] = datetime.utcnow().isoformat()
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    vals = list(updates.values()) + [context_id]
    db.execute(f"UPDATE company_context SET {set_clause} WHERE id = ?", vals)
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/context/<int:context_id>", methods=["DELETE"])
def api_delete_context(context_id):
    db = get_db()
    row = db.execute("SELECT org_id FROM company_context WHERE id = ?", (context_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    db.execute("DELETE FROM company_context WHERE id = ?", (context_id,))
    db.commit()
    return jsonify({"ok": True})


# ---------- Company Activities ----------
@app.route("/api/orgs/<int:org_id>/activities", methods=["GET"])
def api_list_activities(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    rows = db.execute(
        "SELECT * FROM company_activities WHERE org_id = ? ORDER BY created_at DESC",
        (org_id,),
    ).fetchall()
    return jsonify({"ok": True, "activities": [dict(r) for r in rows]})


@app.route("/api/orgs/<int:org_id>/activities", methods=["POST"])
def api_create_activity(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    if not title:
        return jsonify({"error": "title required"}), 400
    now = datetime.utcnow().isoformat()
    db.execute(
        """
        INSERT INTO company_activities
        (org_id, title, description, activity_type, start_date, end_date, priority, status,
         source, verification_status, content_relevance, shareable, requires_approval, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            org_id, title, data.get("description", ""), data.get("activity_type", ""),
            data.get("start_date", ""), data.get("end_date", ""), data.get("priority", "medium"),
            data.get("status", "upcoming"), data.get("source", ""), data.get("verification_status", "unverified"),
            data.get("content_relevance", ""), 1 if data.get("shareable") else 0,
            1 if data.get("requires_approval") else 0, now, now,
        ),
    )
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/activities/<int:activity_id>", methods=["PUT"])
def api_update_activity(activity_id):
    db = get_db()
    row = db.execute("SELECT org_id FROM company_activities WHERE id = ?", (activity_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    data = request.get_json(silent=True) or {}
    fields = [
        "title", "description", "activity_type", "start_date", "end_date", "priority", "status",
        "source", "verification_status", "content_relevance",
    ]
    updates = {f: data[f] for f in fields if f in data}
    if "shareable" in data:
        updates["shareable"] = 1 if data["shareable"] else 0
    if "requires_approval" in data:
        updates["requires_approval"] = 1 if data["requires_approval"] else 0
    if not updates:
        return jsonify({"error": "no fields"}), 400
    updates["updated_at"] = datetime.utcnow().isoformat()
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    vals = list(updates.values()) + [activity_id]
    db.execute(f"UPDATE company_activities SET {set_clause} WHERE id = ?", vals)
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/activities/<int:activity_id>", methods=["DELETE"])
def api_delete_activity(activity_id):
    db = get_db()
    row = db.execute("SELECT org_id FROM company_activities WHERE id = ?", (activity_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    db.execute("DELETE FROM company_activities WHERE id = ?", (activity_id,))
    db.commit()
    return jsonify({"ok": True})


# ---------- Social Profiles ----------
@app.route("/api/orgs/<int:org_id>/social-profiles", methods=["GET"])
def api_list_social_profiles(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    rows = db.execute(
        "SELECT * FROM company_social_profiles WHERE org_id = ? ORDER BY platform",
        (org_id,),
    ).fetchall()
    return jsonify({"ok": True, "social_profiles": [dict(r) for r in rows]})


@app.route("/api/orgs/<int:org_id>/social-profiles", methods=["POST"])
def api_create_social_profile(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    data = request.get_json(silent=True) or {}
    platform = (data.get("platform") or "").strip()
    url = (data.get("url") or "").strip()
    if not platform or not url:
        return jsonify({"error": "platform and url required"}), 400
    db.execute(
        """
        INSERT INTO company_social_profiles
        (org_id, platform, url, verification_status, created_at, updated_at)
        VALUES (?, ?, ?, 'unchecked', ?, ?)
        """,
        (org_id, platform, url, datetime.utcnow().isoformat(), datetime.utcnow().isoformat()),
    )
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/social-profiles/<int:profile_id>", methods=["PUT"])
def api_update_social_profile(profile_id):
    db = get_db()
    row = db.execute("SELECT org_id, url FROM company_social_profiles WHERE id = ?", (profile_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    data = request.get_json(silent=True) or {}
    platform = (data.get("platform") or "").strip()
    url = (data.get("url") or "").strip()
    if not platform or not url:
        return jsonify({"error": "platform and url required"}), 400
    reset_verification = 1 if url != (row["url"] or "") else 0
    db.execute(
        """
        UPDATE company_social_profiles
        SET platform = ?, url = ?, updated_at = ?,
            verification_status = CASE WHEN ? THEN 'unchecked' ELSE verification_status END
        WHERE id = ?
        """,
        (platform, url, datetime.utcnow().isoformat(), reset_verification, profile_id),
    )
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/social-profiles/<int:profile_id>/check", methods=["POST"])
def api_check_social_profile(profile_id):
    db = get_db()
    row = db.execute("SELECT org_id, platform, url FROM company_social_profiles WHERE id = ?", (profile_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    url = row["url"]
    # SSRF protection: block localhost, private networks, and DNS-resolved internal IPs.
    blocked, reason = is_private_url(url)
    if blocked:
        now = datetime.utcnow().isoformat()
        db.execute(
            "UPDATE company_social_profiles SET verification_status = 'blocked', retrieval_error = ?, last_checked = ?, updated_at = ? WHERE id = ?",
            (reason, now, now, profile_id),
        )
        db.commit()
        return jsonify({"ok": True, "verification_status": "blocked", "error": reason})
    try:
        import requests
        try:
            # Redirects are followed only when each target passes SSRF checks.
            resp = safe_http_get(url, timeout=8)
            status = resp.status_code
            title = ""
            desc = ""
            content = ""
            try:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(resp.text, "html.parser")
                if soup.title and soup.title.string:
                    title = soup.title.string.strip()
                mdesc = soup.find("meta", attrs={"name": "description"})
                if mdesc and mdesc.get("content"):
                    desc = mdesc.get("content").strip()
                text = soup.get_text(" ", strip=True)
                content = text[:2000]
            except Exception:
                pass
            db.execute(
                """
                UPDATE company_social_profiles
                SET last_checked = ?, http_status = ?, verification_status = 'inspectable',
                    retrieved_title = ?, retrieved_description = ?, retrieved_content = ?,
                    last_successful_retrieval = ?, retrieval_error = NULL, updated_at = ?
                WHERE id = ?
                """,
                (
                    datetime.utcnow().isoformat(), status, title, desc, content,
                    datetime.utcnow().isoformat(), datetime.utcnow().isoformat(), profile_id,
                ),
            )
            db.commit()
            return jsonify({"ok": True, "http_status": status, "title": title, "description": desc})
        except requests.RequestException as e:
            db.execute(
                "UPDATE company_social_profiles SET last_checked = ?, verification_status = 'error', retrieval_error = ?, updated_at = ? WHERE id = ?",
                (datetime.utcnow().isoformat(), str(e)[:500], datetime.utcnow().isoformat(), profile_id),
            )
            db.commit()
            return jsonify({"ok": True, "verification_status": "error", "error": str(e)[:200]})
    except ImportError:
        return jsonify({"error": "requests library unavailable"}), 500


@app.route("/api/social-profiles/<int:profile_id>", methods=["DELETE"])
def api_delete_social_profile(profile_id):
    db = get_db()
    row = db.execute("SELECT org_id FROM company_social_profiles WHERE id = ?", (profile_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    db.execute("DELETE FROM company_social_profiles WHERE id = ?", (profile_id,))
    db.commit()
    return jsonify({"ok": True})


# ---------- Documents ----------
def _serialize_document(row, include_text=False):
    doc = dict(row)
    doc.pop("file_path", None)
    doc.pop("org_id", None)
    doc["title"] = doc.get("title") or doc.get("original_filename") or doc.get("filename") or "Untitled document"
    doc["category"] = doc.get("category") or "Custom Knowledge"
    doc["tags"] = doc.get("tags") or ""
    doc["description"] = doc.get("description") or ""
    doc["source_name"] = doc.get("source_name") or ""
    doc["source_url"] = doc.get("source_url") or ""
    if not include_text:
        doc.pop("extracted_text", None)
    return doc


def _doc_select_sql(include_text=False):
    text_column = "extracted_text" if include_text else "substr(COALESCE(extracted_text, ''), 1, 260) AS text_preview"
    return f"""
        SELECT id, org_id, filename, original_filename, file_type, file_size,
               extraction_status, extraction_error, title, description, category, tags,
               source_name, source_url, created_at, updated_at, {text_column}
        FROM company_documents
    """


@app.route("/api/orgs/<int:org_id>/documents", methods=["GET"])
def api_list_documents(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    rows = db.execute(
        _doc_select_sql() + " WHERE org_id = ? ORDER BY updated_at DESC, created_at DESC",
        (org_id,),
    ).fetchall()
    return jsonify({"ok": True, "documents": [_serialize_document(r) for r in rows]})


@app.route("/api/orgs/<int:org_id>/documents/search", methods=["GET"])
def api_search_documents(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    query = (request.args.get("q") or "").strip()
    if len(query) < 2:
        return jsonify({"ok": True, "documents": [], "query": query})
    like = f"%{query}%"
    db = get_db()
    rows = db.execute(
        _doc_select_sql(include_text=True)
        + """
        WHERE org_id = ? AND (
            COALESCE(title, '') LIKE ? OR COALESCE(original_filename, '') LIKE ?
            OR COALESCE(description, '') LIKE ? OR COALESCE(category, '') LIKE ?
            OR COALESCE(tags, '') LIKE ? OR COALESCE(source_name, '') LIKE ?
            OR COALESCE(extracted_text, '') LIKE ?
        )
        ORDER BY updated_at DESC LIMIT 50
        """,
        (org_id, like, like, like, like, like, like, like),
    ).fetchall()
    results = []
    needle = query.lower()
    for row in rows:
        doc = _serialize_document(row, include_text=False)
        text = row["extracted_text"] or ""
        lower = text.lower()
        idx = lower.find(needle)
        if idx >= 0:
            start = max(0, idx - 90)
            end = min(len(text), idx + len(query) + 170)
            snippet = ("…" if start else "") + text[start:end].replace("\n", " ").strip() + ("…" if end < len(text) else "")
            doc["match_snippet"] = snippet
        results.append(doc)
    return jsonify({"ok": True, "documents": results, "query": query})


@app.route("/api/orgs/<int:org_id>/documents", methods=["POST"])
def api_upload_document(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    if "file" not in request.files:
        return jsonify({"error": "no file provided"}), 400
    file = request.files["file"]
    if file.filename == "":
        return jsonify({"error": "no file selected"}), 400
    if not allowed_file(file.filename):
        return jsonify({"error": "file type not allowed"}), 400
    filename = secure_filename(file.filename)
    file_type = filename.rsplit(".", 1)[1].lower()
    safe_name = f"{org_id}_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}_{filename}"
    file_path = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)
    file.save(file_path)
    file_size = os.path.getsize(file_path)
    db = get_db()
    now = datetime.utcnow().isoformat()
    cur = db.execute(
        """
        INSERT INTO company_documents
        (org_id, filename, original_filename, file_path, file_type, file_size,
         extraction_status, title, description, category, tags, source_name, source_url,
         created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            org_id, safe_name, file.filename, file_path, file_type, file_size,
            (request.form.get("title") or "").strip(),
            (request.form.get("description") or "").strip(),
            (request.form.get("category") or "Custom Knowledge").strip() or "Custom Knowledge",
            (request.form.get("tags") or "").strip(),
            (request.form.get("source_name") or "").strip(),
            (request.form.get("source_url") or "").strip(),
            now, now,
        ),
    )
    doc_id = cur.lastrowid
    text, error = extract_document_text(file_path, file_type)
    if error:
        db.execute(
            "UPDATE company_documents SET extraction_status = 'error', extraction_error = ?, updated_at = ? WHERE id = ?",
            (error[:500], now, doc_id),
        )
    else:
        db.execute(
            "UPDATE company_documents SET extracted_text = ?, extraction_status = 'done', extraction_error = '', updated_at = ? WHERE id = ?",
            (text, now, doc_id),
        )
    db.commit()
    row = db.execute(_doc_select_sql() + " WHERE id = ?", (doc_id,)).fetchone()
    return jsonify({
        "ok": True,
        "id": doc_id,
        "extraction_status": "done" if not error else "error",
        "error": error,
        "document": _serialize_document(row) if row else None,
    })


@app.route("/api/documents/<int:doc_id>/process", methods=["POST"])
def api_reprocess_document(doc_id):
    db = get_db()
    row = db.execute("SELECT org_id, file_path, file_type FROM company_documents WHERE id = ?", (doc_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    text, error = extract_document_text(row["file_path"], row["file_type"])
    now = datetime.utcnow().isoformat()
    if error:
        db.execute(
            "UPDATE company_documents SET extraction_status = 'error', extraction_error = ?, updated_at = ? WHERE id = ?",
            (error[:500], now, doc_id),
        )
    else:
        db.execute(
            "UPDATE company_documents SET extracted_text = ?, extraction_status = 'done', updated_at = ? WHERE id = ?",
            (text, now, doc_id),
        )
    db.commit()
    return jsonify({"ok": True, "extraction_status": "done" if not error else "error", "error": error})


@app.route("/api/documents/<int:doc_id>", methods=["GET"])
def api_get_document(doc_id):
    db = get_db()
    row = db.execute(
        _doc_select_sql(include_text=True) + " WHERE id = ?",
        (doc_id,),
    ).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    return jsonify({"ok": True, "document": _serialize_document(row, include_text=True)})


@app.route("/api/documents/<int:doc_id>", methods=["POST"])
def api_update_document(doc_id):
    db = get_db()
    row = db.execute("SELECT org_id FROM company_documents WHERE id = ?", (doc_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    data = request.get_json(silent=True) or {}
    fields = ["title", "description", "category", "tags", "source_name", "source_url"]
    updates = {field: data[field] for field in fields if field in data}
    if not updates:
        return jsonify({"error": "no fields"}), 400
    if not str(updates.get("category") or "").strip() and "category" in updates:
        updates["category"] = "Custom Knowledge"
    updates["updated_at"] = datetime.utcnow().isoformat()
    set_clause = ", ".join(f"{key} = ?" for key in updates)
    db.execute(
        f"UPDATE company_documents SET {set_clause} WHERE id = ?",
        list(updates.values()) + [doc_id],
    )
    db.commit()
    saved = db.execute(_doc_select_sql() + " WHERE id = ?", (doc_id,)).fetchone()
    return jsonify({"ok": True, "document": _serialize_document(saved) if saved else None})


@app.route("/api/documents/<int:doc_id>/replace", methods=["POST"])
def api_replace_document(doc_id):
    db = get_db()
    row = db.execute(
        "SELECT org_id, file_path FROM company_documents WHERE id = ?", (doc_id,)
    ).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    if "file" not in request.files:
        return jsonify({"error": "no file provided"}), 400
    file = request.files["file"]
    if file.filename == "":
        return jsonify({"error": "no file selected"}), 400
    if not allowed_file(file.filename):
        return jsonify({"error": "file type not allowed"}), 400
    filename = secure_filename(file.filename)
    file_type = filename.rsplit(".", 1)[1].lower()
    safe_name = f"{row['org_id']}_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}_{filename}"
    file_path = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)
    file.save(file_path)
    file_size = os.path.getsize(file_path)
    text, error = extract_document_text(file_path, file_type)
    now = datetime.utcnow().isoformat()
    old_path = row["file_path"]
    db.execute(
        """
        UPDATE company_documents
        SET filename = ?, original_filename = ?, file_path = ?, file_type = ?, file_size = ?,
            extracted_text = ?, extraction_status = ?, extraction_error = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            safe_name, file.filename, file_path, file_type, file_size,
            text if not error else "", "error" if error else "done",
            (error or "")[:500], now, doc_id,
        ),
    )
    db.commit()
    if old_path and old_path != file_path:
        try:
            if os.path.exists(old_path):
                os.remove(old_path)
        except OSError:
            pass
    saved = db.execute(_doc_select_sql() + " WHERE id = ?", (doc_id,)).fetchone()
    return jsonify({
        "ok": True,
        "extraction_status": "error" if error else "done",
        "error": error,
        "document": _serialize_document(saved) if saved else None,
    })


@app.route("/api/documents/<int:doc_id>/download", methods=["GET"])
def api_download_document(doc_id):
    db = get_db()
    row = db.execute(
        "SELECT org_id, file_path, original_filename, filename FROM company_documents WHERE id = ?",
        (doc_id,),
    ).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    if not row["file_path"] or not os.path.exists(row["file_path"]):
        return jsonify({"error": "file is no longer available"}), 404
    return send_file(
        row["file_path"],
        as_attachment=True,
        download_name=row["original_filename"] or row["filename"] or "document",
    )


@app.route("/api/documents/<int:doc_id>", methods=["DELETE"])
def api_delete_document(doc_id):
    db = get_db()
    row = db.execute("SELECT org_id, file_path FROM company_documents WHERE id = ?", (doc_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    try:
        if os.path.exists(row["file_path"]):
            os.remove(row["file_path"])
    except OSError:
        pass
    db.execute("DELETE FROM company_documents WHERE id = ?", (doc_id,))
    db.commit()
    return jsonify({"ok": True})


# ---------- Approved content knowledge ----------
@app.route("/api/orgs/<int:org_id>/content-knowledge", methods=["GET"])
def api_list_content_knowledge(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    rows = db.execute(
        "SELECT * FROM content_knowledge WHERE org_id = ? ORDER BY created_at DESC, id DESC",
        (org_id,),
    ).fetchall()
    return jsonify({"ok": True, "items": [dict(r) for r in rows]})


@app.route("/api/content-knowledge/<int:item_id>", methods=["GET"])
def api_get_content_knowledge(item_id):
    db = get_db()
    row = db.execute("SELECT * FROM content_knowledge WHERE id = ?", (item_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    return jsonify({"ok": True, "item": dict(row)})


@app.route("/api/content-knowledge/<int:item_id>", methods=["DELETE"])
def api_delete_content_knowledge(item_id):
    db = get_db()
    row = db.execute("SELECT org_id FROM content_knowledge WHERE id = ?", (item_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    db.execute("DELETE FROM content_knowledge WHERE id = ?", (item_id,))
    db.commit()
    return jsonify({"ok": True})


# ---------- Content Pillars ----------
@app.route("/api/orgs/<int:org_id>/pillars", methods=["GET"])
def api_list_pillars(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    rows = db.execute(
        "SELECT * FROM company_content_pillars WHERE org_id = ? ORDER BY pillar_type DESC, sort_order ASC, name",
        (org_id,),
    ).fetchall()
    return jsonify({"ok": True, "pillars": [dict(r) for r in rows]})


@app.route("/api/orgs/<int:org_id>/pillars", methods=["POST"])
def api_create_pillar(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    now = datetime.utcnow().isoformat()
    cur = db.execute(
        """
        INSERT INTO company_content_pillars
        (org_id, name, description, pillar_type, active, sort_order, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            org_id, name, data.get("description", ""), data.get("pillar_type", "primary"),
            0 if data.get("active") is False else 1,
            data.get("sort_order", 0), now, now,
        ),
    )
    db.commit()
    pillar_id = cur.lastrowid
    return jsonify({
        "ok": True,
        "id": pillar_id,
        "pillar": {
            "id": pillar_id,
            "name": name,
            "description": data.get("description", ""),
            "pillar_type": data.get("pillar_type", "primary"),
            "active": 0 if data.get("active") is False else 1,
            "sort_order": data.get("sort_order", 0),
        },
    })


@app.route("/api/pillars/<int:pillar_id>", methods=["PUT"])
def api_update_pillar(pillar_id):
    db = get_db()
    row = db.execute("SELECT org_id FROM company_content_pillars WHERE id = ?", (pillar_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    data = request.get_json(silent=True) or {}
    fields = ["name", "description", "pillar_type", "sort_order"]
    updates = {f: data[f] for f in fields if f in data}
    if "active" in data:
        updates["active"] = 1 if data["active"] else 0
    if not updates:
        return jsonify({"error": "no fields"}), 400
    updates["updated_at"] = datetime.utcnow().isoformat()
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    vals = list(updates.values()) + [pillar_id]
    db.execute(f"UPDATE company_content_pillars SET {set_clause} WHERE id = ?", vals)
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/pillars/<int:pillar_id>", methods=["DELETE"])
def api_delete_pillar(pillar_id):
    db = get_db()
    row = db.execute("SELECT org_id FROM company_content_pillars WHERE id = ?", (pillar_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    db.execute("DELETE FROM company_content_pillars WHERE id = ?", (pillar_id,))
    db.commit()
    return jsonify({"ok": True})


# ---------- Watch Topics ----------
@app.route("/api/orgs/<int:org_id>/watch-topics", methods=["GET"])
def api_list_watch_topics(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    rows = db.execute(
        "SELECT * FROM company_watch_topics WHERE org_id = ? ORDER BY created_at DESC",
        (org_id,),
    ).fetchall()
    return jsonify({"ok": True, "watch_topics": [dict(r) for r in rows]})


@app.route("/api/orgs/<int:org_id>/watch-topics", methods=["POST"])
def api_create_watch_topic(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    data = request.get_json(silent=True) or {}
    topic = (data.get("topic") or "").strip()
    if not topic:
        return jsonify({"error": "topic required"}), 400
    db.execute(
        """
        INSERT INTO company_watch_topics
        (org_id, topic, category, keywords, excluded_keywords, geographic_scope, priority, active, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            org_id, topic, data.get("category", ""), data.get("keywords", ""),
            data.get("excluded_keywords", ""), data.get("geographic_scope", "global"),
            data.get("priority", "medium"), 0 if data.get("active") is False else 1,
            datetime.utcnow().isoformat(), datetime.utcnow().isoformat(),
        ),
    )
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/watch-topics/<int:topic_id>", methods=["PUT"])
def api_update_watch_topic(topic_id):
    db = get_db()
    row = db.execute("SELECT org_id FROM company_watch_topics WHERE id = ?", (topic_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    data = request.get_json(silent=True) or {}
    fields = ["topic", "category", "keywords", "excluded_keywords", "geographic_scope", "priority"]
    updates = {f: data[f] for f in fields if f in data}
    if "active" in data:
        updates["active"] = 1 if data["active"] else 0
    if not updates:
        return jsonify({"error": "no fields"}), 400
    updates["updated_at"] = datetime.utcnow().isoformat()
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    vals = list(updates.values()) + [topic_id]
    db.execute(f"UPDATE company_watch_topics SET {set_clause} WHERE id = ?", vals)
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/watch-topics/<int:topic_id>", methods=["DELETE"])
def api_delete_watch_topic(topic_id):
    db = get_db()
    row = db.execute("SELECT org_id FROM company_watch_topics WHERE id = ?", (topic_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    db.execute("DELETE FROM company_watch_topics WHERE id = ?", (topic_id,))
    db.commit()
    return jsonify({"ok": True})


# ---------- Generation Settings ----------
def _generation_settings_payload(db, org_id):
    settings = load_llm_settings(db, org_id, app.config["SECRET_KEY"])
    row = db.execute(
        "SELECT * FROM generation_settings WHERE org_id = ?", (org_id,)
    ).fetchone()
    payload = {
        "generation_preference": "balanced",
        "prioritize_global": 1,
        "auto_generate": 0,
        "max_generations_per_day": 10,
    }
    if row is not None:
        for key in payload:
            if key in row.keys():
                payload[key] = row[key]
    payload.update({
        "llm_enabled": 1 if settings["enabled"] else 0,
        "llm_provider": settings["provider"],
        "llm_base_url": settings["base_url"],
        "llm_model": settings["model"],
        "llm_temperature": settings["temperature"],
        "llm_max_tokens": settings["max_tokens"],
        "llm_use_content": 1 if settings["use_content"] else 0,
        "llm_use_ideas": 1 if settings["use_ideas"] else 0,
        "llm_use_intelligence": 1 if settings["use_intelligence"] else 0,
        "llm_intel_daily_cap": settings["intel_daily_cap"],
        "llm_last_check_at": settings["last_check_at"],
        "llm_last_check_status": settings["last_check_status"],
        "llm_api_key": "",
        "llm_api_key_set": settings["api_key_stored"],
        "llm_api_key_masked": mask_api_key(settings["api_key"]) if settings["api_key_stored"] else "",
        "llm_ready": is_ready(settings),
        "llm_shape": settings["shape"],
        "llm_provider_defaults": PROVIDER_DEFAULTS,
    })
    return payload


def _redact_settings_row(row):
    if row is None:
        return []
    item = dict(row)
    item["llm_api_key"] = ""
    item["llm_api_key_set"] = bool(row["llm_api_key"]) if "llm_api_key" in row.keys() else False
    return [item]


@app.route("/api/orgs/<int:org_id>/generation-settings", methods=["GET"])
def api_get_generation_settings(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    return jsonify({"ok": True, "settings": _generation_settings_payload(db, org_id)})


@app.route("/api/orgs/<int:org_id>/generation-settings", methods=["POST"])
def api_save_generation_settings(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    data = request.get_json(silent=True) or {}
    updates = {}
    for f in ("generation_preference", "prioritize_global", "auto_generate", "max_generations_per_day"):
        if f in data:
            updates[f] = data[f]
    if "llm_provider" in data:
        updates["llm_provider"] = (data.get("llm_provider") or "openai").strip().lower()
    if "llm_base_url" in data:
        updates["llm_base_url"] = (data.get("llm_base_url") or "").strip()
    if "llm_model" in data:
        updates["llm_model"] = (data.get("llm_model") or "").strip()
    for f in ("llm_enabled", "llm_use_content", "llm_use_ideas", "llm_use_intelligence"):
        if f in data:
            updates[f] = 1 if data.get(f) else 0
    if "llm_temperature" in data:
        try:
            updates["llm_temperature"] = max(0.0, min(2.0, float(data.get("llm_temperature"))))
        except (TypeError, ValueError):
            return jsonify({"error": "invalid llm_temperature"}), 400
    for f, minimum, maximum in (("llm_max_tokens", 1, 32000), ("llm_intel_daily_cap", 0, 500)):
        if f in data:
            try:
                value = int(data.get(f))
            except (TypeError, ValueError):
                return jsonify({"error": "invalid %s" % f}), 400
            updates[f] = max(minimum, min(maximum, value))
    if data.get("llm_clear_api_key"):
        updates["llm_api_key"] = ""
    elif data.get("llm_api_key"):
        raw_key = str(data.get("llm_api_key")).strip()
        if raw_key and set(raw_key) != {"\u2022"} and not raw_key.startswith("\u2022"):
            updates["llm_api_key"] = encrypt_api_key(app.config["SECRET_KEY"], raw_key)
    if not updates:
        return jsonify({"error": "no fields"}), 400
    updates["updated_at"] = datetime.utcnow().isoformat()
    existing = db.execute("SELECT id FROM generation_settings WHERE org_id = ?", (org_id,)).fetchone()
    if existing:
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [org_id]
        db.execute(f"UPDATE generation_settings SET {set_clause} WHERE org_id = ?", vals)
    else:
        cols = ", ".join(updates.keys()) + ", org_id"
        placeholders = ", ".join(["?"] * (len(updates) + 1))
        vals = list(updates.values()) + [org_id]
        db.execute(f"INSERT INTO generation_settings ({cols}) VALUES ({placeholders})", vals)
    db.commit()
    return jsonify({"ok": True, "settings": _generation_settings_payload(db, org_id)})


@app.route("/api/orgs/<int:org_id>/llm/test", methods=["POST"])
def api_llm_test(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    settings = load_llm_settings(db, org_id, app.config["SECRET_KEY"])
    data = request.get_json(silent=True) or {}
    if data.get("provider"):
        settings["provider"] = str(data["provider"]).strip().lower()
        settings["shape"] = provider_shape(settings["provider"])
    if "base_url" in data:
        settings["base_url"] = (data.get("base_url") or "").strip() or default_base_url(settings["provider"])
    if "model" in data:
        settings["model"] = (data.get("model") or "").strip()
    if data.get("api_key"):
        settings["api_key"] = str(data.get("api_key")).strip()
    if not settings.get("model"):
        return jsonify({"ok": False, "error": "Model is required before testing."}), 400
    if not settings.get("base_url"):
        return jsonify({"ok": False, "error": "Base URL is required before testing."}), 400
    if not settings.get("api_key") and settings.get("provider") not in ("ollama", "lmstudio"):
        return jsonify({"ok": False, "error": "API key is required before testing."}), 400
    try:
        result = test_connection(settings)
    except LLMError as exc:
        status = "error: %s" % str(exc)[:180]
        _record_llm_check(db, org_id, status)
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001 - surface unexpected client errors
        _record_llm_check(db, org_id, "error")
        return jsonify({"ok": False, "error": str(exc)}), 400
    _record_llm_check(db, org_id, "ok")
    return jsonify({"ok": True, "model": result.model, "message": "Connection successful."})


def _record_llm_check(db, org_id, status):
    now = datetime.utcnow().isoformat()
    existing = db.execute("SELECT id FROM generation_settings WHERE org_id = ?", (org_id,)).fetchone()
    if existing:
        db.execute(
            "UPDATE generation_settings SET llm_last_check_at = ?, llm_last_check_status = ? WHERE org_id = ?",
            (now, status, org_id),
        )
    else:
        db.execute(
            "INSERT INTO generation_settings (org_id, llm_last_check_at, llm_last_check_status) "
            "VALUES (?, ?, ?)",
            (org_id, now, status),
        )
    db.commit()


@app.route("/api/orgs/<int:org_id>/export", methods=["GET"])
def api_export_org(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    org = db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    if not org:
        return jsonify({"error": "organization not found"}), 404

    def rows(sql, params=()):
        return [dict(row) for row in db.execute(sql, params).fetchall()]

    profile = db.execute("SELECT * FROM company_profiles WHERE org_id = ?", (org_id,)).fetchone()
    documents = rows(_doc_select_sql(include_text=True) + " WHERE org_id = ? ORDER BY id", (org_id,))
    settings_row = db.execute(
        "SELECT * FROM generation_settings WHERE org_id = ?", (org_id,)
    ).fetchone()
    export = {
        "exported_at": datetime.utcnow().isoformat(),
        "organization": dict(org),
        "profile": dict(profile) if profile else None,
        "context": rows("SELECT * FROM company_context WHERE org_id = ? ORDER BY id", (org_id,)),
        "activities": rows("SELECT * FROM company_activities WHERE org_id = ? ORDER BY id", (org_id,)),
        "social_profiles": rows("SELECT * FROM company_social_profiles WHERE org_id = ? ORDER BY id", (org_id,)),
        "watch_topics": rows("SELECT * FROM company_watch_topics WHERE org_id = ? ORDER BY id", (org_id,)),
        "content_pillars": rows("SELECT * FROM company_content_pillars WHERE org_id = ? ORDER BY id", (org_id,)),
        "documents": [_serialize_document(row, include_text=True) for row in documents],
        "platforms": rows("SELECT * FROM platforms WHERE org_id = ? ORDER BY id", (org_id,)),
        "ideas": rows("SELECT * FROM content_ideas WHERE org_id = ? ORDER BY id", (org_id,)),
        "tasks": rows("SELECT * FROM daily_tasks WHERE org_id = ? ORDER BY id", (org_id,)),
        "content_knowledge": rows("SELECT * FROM content_knowledge WHERE org_id = ? ORDER BY id", (org_id,)),
        "intelligence_briefs": rows("SELECT * FROM intelligence_briefs WHERE org_id = ? ORDER BY id", (org_id,)),
        "generation_settings": _redact_settings_row(settings_row),
        "performance_integrations": [
            {key: value for key, value in row.items() if key != "access_token"}
            for row in rows("SELECT * FROM performance_integrations WHERE org_id = ? ORDER BY id", (org_id,))
        ],
        "task_boost_profiles": rows("SELECT * FROM task_boost_profiles WHERE org_id = ? ORDER BY id", (org_id,)),
        "task_performance_entries": rows("SELECT * FROM task_performance_entries WHERE org_id = ? ORDER BY id", (org_id,)),
        "task_performance_daily": rows("SELECT * FROM task_performance_daily WHERE org_id = ? ORDER BY id", (org_id,)),
        "task_performance_images": [
            {key: value for key, value in row.items() if key != "file_path"}
            for row in rows("SELECT * FROM task_performance_images WHERE org_id = ? ORDER BY id", (org_id,))
        ],
    }
    filename = f"organization-{org_id}-{date.today().isoformat()}.json"
    return Response(
        json.dumps(export, indent=2, default=str),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ============================================================
# Phase 3: Global Intelligence Collection
# ============================================================

def compute_content_hash(title, source_url):
    base = ((title or "").strip().lower() + "|" + (source_url or "").strip()).encode("utf-8")
    return hashlib.sha256(base).hexdigest()


def _is_disallowed_ip(ip):
    return not ip.is_global


def is_private_url(url):
    """Reject non-public targets to prevent SSRF, including DNS-resolved IPs."""
    try:
        from urllib.parse import urlparse
        parsed = urlparse((url or "").strip())
        scheme = (parsed.scheme or "").lower()
        host = (parsed.hostname or "").lower()
        if scheme not in ("http", "https"):
            return True, "non-http scheme"
        if not host:
            return True, "missing host"
        if host == "localhost" or host.endswith(".localhost"):
            return True, "localhost blocked"
        try:
            if _is_disallowed_ip(ipaddress.ip_address(host)):
                return True, "private network blocked"
            return False, ""
        except ValueError:
            pass
        try:
            infos = socket.getaddrinfo(host, None)
        except (socket.gaierror, OSError):
            return True, "host could not be resolved"
        for info in infos:
            try:
                ip = ipaddress.ip_address(info[4][0])
            except ValueError:
                continue
            if _is_disallowed_ip(ip):
                return True, "private network blocked"
        return False, ""
    except Exception:
        return True, "invalid url"


def safe_http_get(url, timeout=10, max_redirects=3, headers=None):
    """GET a public URL, validating every redirect target against SSRF rules."""
    import requests
    from urllib.parse import urljoin

    headers = headers or {"User-Agent": "ContentCalendar/1.0"}
    current = url
    for _ in range(max_redirects + 1):
        blocked, reason = is_private_url(current)
        if blocked:
            raise ValueError(reason)
        resp = requests.get(current, timeout=timeout, headers=headers, allow_redirects=False)
        if resp.is_redirect:
            location = resp.headers.get("Location")
            if not location:
                return resp
            current = urljoin(current, location)
            continue
        return resp
    raise ValueError("too many redirects")


def _seed_default_sources():
    db = get_db()
    count = db.execute("SELECT COUNT(*) AS c FROM activity_sources").fetchone()["c"]
    if count > 0:
        return
    default_sources = [
        ("GDELT World News", "gdelt", "https://api.gdeltproject.org/api/v2/doc/doc?query=%22artificial+intelligence%22&mode=artlist&format=json&maxrecords=25"),
        ("TechCrunch RSS", "rss", "https://techcrunch.com/feed/"),
        ("The Verge RSS", "rss", "https://www.theverge.com/rss/index.xml"),
        ("Ars Technica RSS", "rss", "https://feeds.arstechnica.com/arstechnica/index"),
        ("Reuters Technology RSS", "rss", "https://www.reuters.com/podcasts/technology/"),
        ("MIT Technology Review RSS", "rss", "https://www.technologyreview.com/feed/"),
    ]
    now = datetime.utcnow().isoformat()
    for name, stype, url in default_sources:
        db.execute(
            "INSERT INTO activity_sources (name, source_type, url, active, created_at, updated_at) VALUES (?, ?, ?, 1, ?, ?)",
            (name, stype, url, now, now),
        )
    db.commit()


@app.route("/api/intelligence/sources", methods=["GET"])
def api_list_sources():
    db = get_db()
    rows = db.execute("SELECT * FROM activity_sources ORDER BY name").fetchall()
    return jsonify({"ok": True, "sources": [dict(r) for r in rows]})


@app.route("/api/intelligence/sources", methods=["POST"])
def api_create_source():
    db = get_db()
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    source_type = (data.get("source_type") or "").strip()
    url = (data.get("url") or "").strip()
    if not name or not source_type:
        return jsonify({"error": "name and source_type required"}), 400
    if source_type not in ("rss", "gdelt", "website", "manual"):
        return jsonify({"error": "invalid source_type"}), 400
    if url:
        blocked, reason = is_private_url(url)
        if blocked:
            return jsonify({"error": reason}), 400
    now = datetime.utcnow().isoformat()
    db.execute(
        "INSERT INTO activity_sources (name, source_type, url, active, created_at, updated_at) VALUES (?, ?, ?, 1, ?, ?)",
        (name, source_type, url, now, now),
    )
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/intelligence/sources/<int:source_id>", methods=["PUT"])
def api_update_source(source_id):
    db = get_db()
    row = db.execute("SELECT id FROM activity_sources WHERE id = ?", (source_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    data = request.get_json(silent=True) or {}
    fields = ["name", "source_type", "url", "active"]
    updates = {}
    for f in fields:
        if f in data:
            if f == "active":
                updates[f] = 1 if data[f] else 0
            else:
                updates[f] = data[f]
    if "url" in updates:
        blocked, reason = is_private_url(updates["url"] or "")
        if blocked:
            return jsonify({"error": reason}), 400
    if not updates:
        return jsonify({"error": "no fields"}), 400
    updates["updated_at"] = datetime.utcnow().isoformat()
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    vals = list(updates.values()) + [source_id]
    db.execute(f"UPDATE activity_sources SET {set_clause} WHERE id = ?", vals)
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/intelligence/sources/<int:source_id>", methods=["DELETE"])
def api_delete_source(source_id):
    db = get_db()
    row = db.execute("SELECT id FROM activity_sources WHERE id = ?", (source_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    db.execute("DELETE FROM activity_sources WHERE id = ?", (source_id,))
    db.commit()
    return jsonify({"ok": True})


def _xml_local(tag):
    return (tag or "").rsplit("}", 1)[-1].lower()


def _xml_node_text(node, names):
    for child in list(node):
        if _xml_local(child.tag) in names:
            text = "".join(child.itertext()).strip()
            if text:
                return text
    return ""


def _collect_rss(source):
    """Collect articles from RSS or Atom feeds. Returns list of item dicts."""
    url = source["url"]
    items = []
    try:
        resp = safe_http_get(url, timeout=12)
        resp.raise_for_status()
        from xml.etree import ElementTree as ET
        root = ET.fromstring(resp.content)
        # Support both RSS <item> and Atom <entry> documents.
        nodes = [n for n in root.iter() if _xml_local(n.tag) in ("item", "entry")]
        for item in nodes[:40]:
            title = _xml_node_text(item, {"title"})
            link = _xml_node_text(item, {"link"})
            if not link:
                for child in list(item):
                    if _xml_local(child.tag) == "link" and child.attrib.get("href"):
                        link = child.attrib["href"]
                        break
            desc = _xml_node_text(item, {"description", "summary", "content", "encoded"})
            pub = _xml_node_text(item, {"pubdate", "published", "updated", "date"})
            if not title:
                continue
            desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", desc or "")).strip()
            items.append({
                "title": title.strip(),
                "description": desc,
                "source_url": (link or "").strip(),
                "published_at": pub.strip(),
                "source_name": source["name"],
            })
    except Exception as e:
        items = {"_error": str(e)[:300]}
    return items


def _collect_gdelt(source):
    """Collect articles from GDELT DOC 2.0 API. Returns list of item dicts."""
    url = source["url"]
    items = []
    try:
        resp = safe_http_get(url, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        articles = data.get("articles", []) if isinstance(data, dict) else []
        for a in articles[:30]:
            title = a.get("title") or ""
            link = a.get("url") or ""
            desc = a.get("seendescription") or a.get("description") or ""
            pub = a.get("seendate") or ""
            if not title:
                continue
            items.append({
                "title": title.strip(),
                "description": desc.strip(),
                "source_url": link.strip(),
                "published_at": pub.strip(),
                "source_name": source["name"],
            })
    except Exception as e:
        items = {"_error": str(e)[:300]}
    return items


def _store_global_activity(item, source_name):
    """Dedup-aware insert of a global activity. Returns (inserted, activity_id)."""
    db = get_db()
    title = (item.get("title") or "").strip()
    source_url = (item.get("source_url") or "").strip()
    description = (item.get("description") or "").strip()
    published_at = (item.get("published_at") or "").strip()
    content_hash = compute_content_hash(title, source_url)

    # Dedup by content hash
    existing = db.execute(
        "SELECT id FROM global_activities WHERE content_hash = ?", (content_hash,)
    ).fetchone()
    if existing:
        return False, existing["id"]

    # Dedup by source URL
    if source_url:
        existing = db.execute(
            "SELECT id FROM global_activities WHERE source_url = ?", (source_url,)
        ).fetchone()
        if existing:
            return False, existing["id"]

    # Simple title similarity guard: skip near-duplicate titles already present
    if title:
        similar = db.execute(
            "SELECT id FROM global_activities WHERE title = ? LIMIT 1", (title,)
        ).fetchone()
        if similar:
            return False, similar["id"]

    cat = _categorize(title + " " + description)
    now = datetime.utcnow().isoformat()
    cur = db.execute(
        """
        INSERT INTO global_activities
        (title, description, category, source_name, source_url, published_at, discovered_at,
         event_date, importance_score, verification_status, content_hash, language, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 'unverified', ?, 'en', 'active', ?, ?)
        """,
        (
            title, description, cat, source_name, source_url, published_at, now,
            published_at, content_hash, now, now,
        ),
    )
    db.commit()
    return True, cur.lastrowid


def _categorize(text):
    text = (text or "").lower()
    cats = {
        "technology": ["software", "tech", "computer", "digital", "app", "platform", "api", "code"],
        "artificial intelligence": ["ai", "artificial intelligence", "machine learning", "llm", "generative", "neural"],
        "cybersecurity": ["cyber", "security", "breach", "hack", "vulnerability", "malware", "phishing"],
        "business": ["business", "company", "corporate", "enterprise", "startup", "ceo", "revenue"],
        "economy": ["economy", "economic", "inflation", "market", "stock", "finance", "bank"],
        "marketing": ["marketing", "advertising", "brand", "campaign", "seo", "social media"],
        "science": ["science", "research", "study", "discovery", "scientist", "experiment"],
        "innovation": ["innovation", "invention", "breakthrough", "new technology"],
        "government": ["government", "policy", "regulation", "law", "legislation"],
        "regulations": ["regulation", "compliance", "rule", "standard"],
        "healthcare": ["health", "medical", "hospital", "patient", "medicine"],
        "education": ["education", "school", "university", "student", "learning"],
        "environment": ["environment", "climate", "green", "sustainability", "carbon"],
        "energy": ["energy", "oil", "gas", "electricity", "renewable", "solar", "wind"],
        "retail": ["retail", "store", "shopping", "consumer", "e-commerce"],
        "construction": ["construction", "building", "infrastructure", "architecture"],
        "hospitality": ["hospitality", "hotel", "tourism", "travel", "restaurant"],
        "food industry": ["food", "restaurant", "culinary", "beverage"],
        "entrepreneurship": ["entrepreneur", "startup", "founder", "venture"],
        "social media": ["facebook", "twitter", "linkedin", "instagram", "tiktok", "threads"],
        "world events": ["world", "global", "international", "war", "conflict"],
    }
    best = "other"
    best_score = 0
    for cat, kws in cats.items():
        score = sum(1 for kw in kws if kw in text)
        if score > best_score:
            best_score = score
            best = cat
    return best


def _record_job(job_name, status, error_message=None):
    db = get_db()
    row = db.execute("SELECT id FROM collection_jobs WHERE job_name = ?", (job_name,)).fetchone()
    now = datetime.utcnow().isoformat()
    if row:
        updates = {"status": status, "last_run": now, "updated_at": now}
        if status == "completed":
            updates["last_successful"] = now
            updates["run_count"] = (db.execute("SELECT run_count FROM collection_jobs WHERE id = ?", (row["id"],)).fetchone()["run_count"] or 0) + 1
        if error_message:
            updates["error_message"] = error_message
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [row["id"]]
        db.execute(f"UPDATE collection_jobs SET {set_clause} WHERE id = ?", vals)
    else:
        db.execute(
            "INSERT INTO collection_jobs (job_name, status, last_run, run_count, created_at, updated_at) VALUES (?, ?, ?, 0, ?, ?)",
            (job_name, status, now, now, now),
        )
    db.commit()


@app.route("/api/intelligence/global", methods=["GET"])
def api_list_global():
    db = get_db()
    category = request.args.get("category")
    source = request.args.get("source")
    country = request.args.get("country")
    q = request.args.get("q")
    sql = "SELECT * FROM global_activities WHERE status = 'active'"
    params = []
    if category:
        sql += " AND category = ?"
        params.append(category)
    if source:
        sql += " AND source_name = ?"
        params.append(source)
    if country:
        sql += " AND country = ?"
        params.append(country)
    if q:
        sql += " AND (title LIKE ? OR description LIKE ?)"
        params.extend([f"%{q}%", f"%{q}%"])
    sql += " ORDER BY published_at DESC, discovered_at DESC LIMIT 200"
    rows = db.execute(sql, params).fetchall()
    return jsonify({"ok": True, "activities": [dict(r) for r in rows]})


@app.route("/api/intelligence/collect", methods=["POST"])
def api_collect():
    """Manually trigger global intelligence collection."""
    db = get_db()
    _seed_default_sources()
    sources = db.execute("SELECT * FROM activity_sources WHERE active = 1").fetchall()
    total_inserted = 0
    total_errors = 0
    results = []
    for s in sources:
        job_name = f"collect:{s['name']}"
        _record_job(job_name, "running")
        try:
            if s["source_type"] in ("rss", "gdelt"):
                blocked, reason = is_private_url(s["url"])
                if blocked:
                    _record_job(job_name, "failed", reason)
                    total_errors += 1
                    results.append({"source": s["name"], "error": reason})
                    continue
            if s["source_type"] == "rss":
                items = _collect_rss(dict(s))
            elif s["source_type"] == "gdelt":
                items = _collect_gdelt(dict(s))
            else:
                items = []
            if isinstance(items, dict) and "_error" in items:
                _record_job(job_name, "failed", items["_error"])
                total_errors += 1
                results.append({"source": s["name"], "error": items["_error"]})
                continue
            inserted = 0
            for item in items:
                was_inserted, _ = _store_global_activity(item, s["name"])
                if was_inserted:
                    inserted += 1
            _record_job(job_name, "completed")
            total_inserted += inserted
            results.append({"source": s["name"], "inserted": inserted, "fetched": len(items)})
        except Exception as e:
            _record_job(job_name, "failed", str(e)[:300])
            total_errors += 1
            results.append({"source": s["name"], "error": str(e)[:200]})
    return jsonify({"ok": True, "inserted": total_inserted, "errors": total_errors, "results": results})


@app.route("/api/intelligence/stats", methods=["GET"])
def api_intelligence_stats():
    db = get_db()
    total = db.execute("SELECT COUNT(*) AS c FROM global_activities").fetchone()["c"]
    by_category = db.execute(
        "SELECT category, COUNT(*) AS c FROM global_activities WHERE status='active' GROUP BY category"
    ).fetchall()
    last_collect = db.execute(
        "SELECT MAX(discovered_at) AS m FROM global_activities"
    ).fetchone()["m"]
    return jsonify({
        "ok": True,
        "total_activities": total,
        "by_category": [dict(r) for r in by_category],
        "last_collection": last_collect,
    })


# ============================================================
# Phase 4: Company Intelligence - Relevance Matching Engine
# ============================================================

def _org_context_text(org_id):
    """Gather all searchable text for an organization from profile, context, activities."""
    db = get_db()
    parts = []
    profile = db.execute("SELECT * FROM company_profiles WHERE org_id = ?", (org_id,)).fetchone()
    if profile:
        p = dict(profile)
        for f in ("company_name", "company_description", "industry", "sub_industry", "country", "city",
                  "products", "services", "target_audience", "unique_selling_points",
                  "brand_positioning", "brand_voice", "communication_style", "brand_guidelines",
                  "preferred_terminology", "industry_keywords", "keywords_to_avoid"):
            v = p.get(f) or ""
            if v:
                parts.append(v)
    contexts = db.execute("SELECT title, description, category FROM company_context WHERE org_id = ? AND status = 'active'", (org_id,)).fetchall()
    for c in contexts:
        if c["title"]:
            parts.append(c["title"])
        if c["description"]:
            parts.append(c["description"])
    activities = db.execute("SELECT title, description FROM company_activities WHERE org_id = ? AND status IN ('upcoming','active')", (org_id,)).fetchall()
    for a in activities:
        if a["title"]:
            parts.append(a["title"])
        if a["description"]:
            parts.append(a["description"])
    watch = db.execute("SELECT topic, keywords, excluded_keywords, geographic_scope FROM company_watch_topics WHERE org_id = ? AND active = 1", (org_id,)).fetchall()
    for w in watch:
        if w["topic"]:
            parts.append(w["topic"])
        if w["keywords"]:
            parts.append(w["keywords"])
    return " ".join(parts)


def _org_keywords(org_id):
    """Return (positive_keywords, negative_keywords, country, city) for an org."""
    db = get_db()
    positive = []
    negative = []
    country = ""
    city = ""
    profile = db.execute("SELECT * FROM company_profiles WHERE org_id = ?", (org_id,)).fetchone()
    if profile:
        p = dict(profile)
        country = (p.get("country") or "").strip()
        city = (p.get("city") or "").strip()
        for f in ("industry", "sub_industry", "products", "services", "target_audience",
                  "unique_selling_points", "industry_keywords"):
            v = p.get(f) or ""
            if v:
                positive.extend([k.strip() for k in v.split(",") if k.strip()])
        v = p.get("keywords_to_avoid") or ""
        if v:
            negative.extend([k.strip() for k in v.split(",") if k.strip()])
    watch = db.execute("SELECT keywords, excluded_keywords FROM company_watch_topics WHERE org_id = ? AND active = 1", (org_id,)).fetchall()
    for w in watch:
        if w["keywords"]:
            positive.extend([k.strip() for k in w["keywords"].split(",") if k.strip()])
        if w["excluded_keywords"]:
            negative.extend([k.strip() for k in w["excluded_keywords"].split(",") if k.strip()])
    return positive, negative, country, city


def _text_contains_any(text, keywords):
    text_l = (text or "").lower()
    return [k for k in keywords if k and k.lower() in text_l]


def _relevance_level(score):
    if score >= 70:
        return "high"
    if score >= 40:
        return "medium"
    if score >= 1:
        return "low"
    return "not_relevant"


def _impact_type(category, matched_keywords):
    cat = (category or "").lower()
    mkw = " ".join(matched_keywords or []).lower()
    if any(k in mkw for k in ("regulation", "law", "compliance", "policy")):
        return "regulatory_change"
    if any(k in mkw for k in ("competitor", "rival", "launch", "product")):
        return "competitive_development"
    if any(k in mkw for k in ("customer", "client", "user", "demand")):
        return "customer_interest"
    if cat in ("business", "economy", "finance"):
        return "opportunity"
    return "general_information"


def compute_relevance(org_id, activity):
    """Deterministic relevance scoring. Returns dict with score, level, reasons, keywords, negatives, impact."""
    db = get_db()
    title = activity.get("title") or ""
    description = activity.get("description") or ""
    category = activity.get("category") or ""
    activity_country = (activity.get("country") or "").strip()
    combined = (title + " " + description).strip()

    positive, negative, org_country, org_city = _org_keywords(org_id)

    score = 0
    reasons = []
    matched_keywords = []
    negatives = []

    # Direct service/product match: +30
    svc_matches = _text_contains_any(combined, positive)
    if svc_matches:
        score += 30
        matched_keywords.extend(svc_matches[:5])
        reasons.append(f"Direct match with company services/products: {', '.join(svc_matches[:3])}")

    # Industry match: +25
    ind_matches = _text_contains_any(combined, [k for k in positive if k.lower() in ((activity.get("industry") or "") + " " + combined).lower()])
    # Use industry/sub-industry keywords specifically
    profile = db.execute("SELECT industry, sub_industry, industry_keywords FROM company_profiles WHERE org_id = ?", (org_id,)).fetchone()
    ind_keywords = []
    if profile:
        for f in ("industry", "sub_industry", "industry_keywords"):
            v = profile[f] or ""
            ind_keywords.extend([k.strip() for k in v.split(",") if k.strip()])
    ind_matches = _text_contains_any(combined, ind_keywords)
    if ind_matches:
        score += 25
        for k in ind_matches:
            if k not in matched_keywords:
                matched_keywords.append(k)
        reasons.append(f"Industry match: {', '.join(ind_matches[:3])}")

    # Watch topic match: +20
    watch = db.execute("SELECT topic, keywords FROM company_watch_topics WHERE org_id = ? AND active = 1", (org_id,)).fetchall()
    topic_matches = []
    for w in watch:
        wkeys = [k.strip() for k in (w["keywords"] or "").split(",") if k.strip()]
        wm = _text_contains_any(combined, wkeys) or ([w["topic"]] if w["topic"].lower() in combined.lower() else [])
        if wm:
            topic_matches.append((w["topic"], wm))
    if topic_matches:
        score += 20
        for _, kws in topic_matches:
            for k in kws:
                if k not in matched_keywords:
                    matched_keywords.append(k)
        reasons.append(f"Watch topic match: {', '.join(t[0] for t in topic_matches[:3])}")

    # Active project/context connection: +15
    contexts = db.execute("SELECT title, description FROM company_context WHERE org_id = ? AND status = 'active'", (org_id,)).fetchall()
    ctx_matches = _text_contains_any(combined, [c["title"] for c in contexts if c["title"]])
    ctx_matches += _text_contains_any(combined, [c["description"] for c in contexts if c["description"]])
    if ctx_matches:
        score += 15
        reasons.append("Connects to an active company project or context")

    # Geographic relevance: +10
    geo_match = False
    if org_country and activity_country and org_country.lower() == activity_country.lower():
        geo_match = True
    if org_city and activity_country and org_city.lower() in activity_country.lower():
        geo_match = True
    watch_geo = db.execute("SELECT geographic_scope FROM company_watch_topics WHERE org_id = ? AND active = 1", (org_id,)).fetchall()
    if not geo_match and any(w["geographic_scope"] == "global" for w in watch_geo):
        geo_match = True
    if geo_match:
        score += 10
        reasons.append("Geographically relevant to the organization")

    # General business relevance: +5
    if category in ("business", "economy", "finance", "entrepreneurship", "innovation"):
        score += 5
        reasons.append("General business relevance")

    # Negative scoring
    neg_matches = _text_contains_any(combined, negative)
    if neg_matches:
        score -= 20 * len(neg_matches)
        negatives.extend(neg_matches)
        reasons.append(f"Excluded keywords present: {', '.join(neg_matches[:3])}")
    # dedup negatives
    negatives = list(dict.fromkeys(negatives))

    # Outdated development: -10 (older than 30 days)
    try:
        pub = activity.get("published_at") or ""
        if pub:
            from datetime import datetime as _dt
            pub_date = _dt.fromisoformat(pub.replace("Z", "+00:00")) if "T" in pub else _dt.strptime(pub, "%a, %d %b %Y %H:%M:%S %Z")
            if (datetime.utcnow() - pub_date.replace(tzinfo=None)).days > 30:
                score -= 10
                reasons.append("Development is older than 30 days")
    except Exception:
        pass

    score = max(0, min(100, score))
    level = _relevance_level(score)
    impact = _impact_type(category, matched_keywords)

    explanation = "; ".join(reasons) if reasons else "No significant match with company profile or watch topics."
    if negatives:
        explanation += " | Negative signals: " + ", ".join(negatives)

    return {
        "relevance_score": score,
        "relevance_level": level,
        "match_reason": explanation,
        "matched_keywords": ", ".join(matched_keywords[:10]),
        "negative_matches": ", ".join(negatives[:10]),
        "impact_type": impact,
        "geographic_relevance": geo_match,
    }


@app.route("/api/orgs/<int:org_id>/intelligence/match", methods=["POST"])
def api_run_matching(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    activities = db.execute("SELECT * FROM global_activities WHERE status = 'active' ORDER BY published_at DESC").fetchall()
    matched = 0
    for a in activities:
        a_dict = dict(a)
        rel = compute_relevance(org_id, a_dict)
        # Upsert match
        existing = db.execute(
            "SELECT id FROM organization_activity_matches WHERE org_id = ? AND activity_id = ?",
            (org_id, a["id"]),
        ).fetchone()
        now = datetime.utcnow().isoformat()
        if existing:
            db.execute(
                """
                UPDATE organization_activity_matches
                SET relevance_score = ?, relevance_level = ?, match_reason = ?,
                    matched_keywords = ?, impact_type = ?, updated_at = ?
                WHERE id = ?
                """,
                (rel["relevance_score"], rel["relevance_level"], rel["match_reason"],
                 rel["matched_keywords"], rel["impact_type"], now, existing["id"]),
            )
        else:
            db.execute(
                """
                INSERT INTO organization_activity_matches
                (org_id, activity_id, relevance_score, relevance_level, match_reason,
                 matched_keywords, impact_type, review_status, content_opportunity, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?)
                """,
                (org_id, a["id"], rel["relevance_score"], rel["relevance_level"],
                 rel["match_reason"], rel["matched_keywords"], rel["impact_type"], now, now),
            )
        matched += 1
    db.commit()
    return jsonify({"ok": True, "matched": matched})


@app.route("/api/orgs/<int:org_id>/intelligence", methods=["GET"])
def api_org_intelligence(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    review = request.args.get("review")  # pending, accepted, rejected, reviewed, dismissed
    level = request.args.get("level")
    state = request.args.get("state")  # active, saved, dismissed, converted
    sql = """
        SELECT m.*, ga.title, ga.description, ga.category, ga.source_name, ga.source_url,
               ga.published_at, ga.discovered_at, ga.event_date, ga.importance_score,
               ga.country, ga.subcategory, ga.llm_summary, ga.llm_category,
               ga.llm_subcategory, ga.llm_impact_type, ga.llm_entities,
               ga.llm_importance, ga.llm_model, ga.llm_updated_at
        FROM organization_activity_matches m
        JOIN global_activities ga ON ga.id = m.activity_id
        WHERE m.org_id = ? AND ga.status = 'active'
    """
    params = [org_id]
    if review:
        sql += " AND m.review_status = ?"
        params.append(review)
    if level:
        sql += " AND m.relevance_level = ?"
        params.append(level)
    if state == "active":
        sql += " AND COALESCE(m.dismissed_at, '') = ''"
    elif state == "saved":
        sql += " AND COALESCE(m.saved_at, '') != '' AND COALESCE(m.dismissed_at, '') = ''"
    elif state == "dismissed":
        sql += " AND COALESCE(m.dismissed_at, '') != ''"
    elif state == "converted":
        sql += " AND m.content_idea_id IS NOT NULL"
    sql += " ORDER BY m.relevance_score DESC, ga.published_at DESC"
    rows = db.execute(sql, params).fetchall()
    return jsonify({"ok": True, "matches": [dict(r) for r in rows]})


def _ai_result_response(result):
    if result.get("ok"):
        return jsonify(result)
    reason = result.get("reason")
    payload = dict(result)
    if reason == "disabled":
        payload["error"] = "Enable LLM intelligence in Settings \u2192 AI configuration."
        return jsonify(payload), 400
    if reason == "cap":
        payload["error"] = "Daily intelligence AI limit reached."
        return jsonify(payload), 429
    payload.setdefault("error", "AI analysis failed.")
    return jsonify(payload), 400


def _int_list(data, key):
    values = data.get(key)
    if not isinstance(values, list):
        return None
    result = []
    for value in values:
        try:
            result.append(int(value))
        except (TypeError, ValueError):
            continue
    return result or None


@app.route("/api/orgs/<int:org_id>/intelligence/enrich", methods=["POST"])
def api_intelligence_enrich(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    try:
        limit = int(data.get("limit") or 10)
    except (TypeError, ValueError):
        limit = 10
    result = intelligence_ai.enrich_activities(
        get_db(), org_id,
        activity_ids=_int_list(data, "activity_ids"),
        limit=limit,
    )
    return _ai_result_response(result)


@app.route("/api/orgs/<int:org_id>/intelligence/analyze", methods=["POST"])
def api_intelligence_analyze(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    try:
        limit = int(data.get("limit") or 10)
    except (TypeError, ValueError):
        limit = 10
    result = intelligence_ai.analyze_matches(
        get_db(), org_id,
        match_ids=_int_list(data, "match_ids"),
        limit=limit,
    )
    return _ai_result_response(result)


@app.route("/api/orgs/<int:org_id>/intelligence/brief", methods=["POST"])
def api_intelligence_brief(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    result = intelligence_ai.generate_brief(
        get_db(), org_id,
        start=(data.get("start") or "").strip() or None,
        end=(data.get("end") or "").strip() or None,
    )
    return _ai_result_response(result)


@app.route("/api/orgs/<int:org_id>/intelligence/briefs", methods=["GET"])
def api_intelligence_briefs(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    try:
        limit = int(request.args.get("limit") or 20)
    except (TypeError, ValueError):
        limit = 20
    return jsonify({"ok": True, "briefs": intelligence_ai.list_briefs(get_db(), org_id, limit)})


@app.route("/api/orgs/<int:org_id>/intelligence/suggest-topics", methods=["POST"])
def api_intelligence_suggest_topics(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    try:
        limit = int(data.get("limit") or 5)
    except (TypeError, ValueError):
        limit = 5
    result = intelligence_ai.suggest_topics(get_db(), org_id, limit=limit)
    return _ai_result_response(result)


@app.route("/api/orgs/<int:org_id>/intelligence/opportunities/synthesize", methods=["POST"])
def api_intelligence_synthesize_opportunities(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    try:
        limit = int(data.get("limit") or 10)
    except (TypeError, ValueError):
        limit = 10
    result = intelligence_ai.synthesize_opportunities(
        get_db(), org_id,
        opportunity_ids=_int_list(data, "opportunity_ids"),
        limit=limit,
    )
    return _ai_result_response(result)


@app.route("/api/matches/<int:match_id>/review", methods=["POST"])
def api_review_match(match_id):
    db = get_db()
    row = db.execute("SELECT org_id, activity_id FROM organization_activity_matches WHERE id = ?", (match_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    data = request.get_json(silent=True) or {}
    status = data.get("review_status")
    if status not in ("accepted", "rejected", "reviewed"):
        return jsonify({"error": "invalid review_status"}), 400
    now = datetime.utcnow().isoformat()
    db.execute(
        "UPDATE organization_activity_matches SET review_status = ?, reviewed_at = ?, updated_at = ? WHERE id = ?",
        (status, now, now, match_id),
    )
    db.commit()
    return jsonify({"ok": True, "review_status": status, "reviewed_at": now})


@app.route("/api/matches/<int:match_id>/action", methods=["POST"])
def api_match_action(match_id):
    db = get_db()
    row = db.execute(
        "SELECT org_id, review_status, saved_at, dismissed_at FROM organization_activity_matches WHERE id = ?",
        (match_id,),
    ).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    data = request.get_json(silent=True) or {}
    action = data.get("action")
    now = datetime.utcnow().isoformat()
    if action == "save":
        db.execute(
            "UPDATE organization_activity_matches SET saved_at = ?, dismissed_at = '', updated_at = ? WHERE id = ?",
            (now, now, match_id),
        )
        result = {"saved_at": now, "dismissed_at": "", "review_status": row["review_status"]}
    elif action == "unsave":
        db.execute(
            "UPDATE organization_activity_matches SET saved_at = '', updated_at = ? WHERE id = ?",
            (now, match_id),
        )
        result = {"saved_at": "", "dismissed_at": row["dismissed_at"] or "", "review_status": row["review_status"]}
    elif action == "dismiss":
        db.execute(
            "UPDATE organization_activity_matches SET dismissed_at = ?, saved_at = '', review_status = 'dismissed', reviewed_at = ?, updated_at = ? WHERE id = ?",
            (now, now, now, match_id),
        )
        result = {"saved_at": "", "dismissed_at": now, "review_status": "dismissed"}
    elif action == "restore":
        db.execute(
            "UPDATE organization_activity_matches SET dismissed_at = '', review_status = 'reviewed', reviewed_at = ?, updated_at = ? WHERE id = ?",
            (now, now, match_id),
        )
        result = {"saved_at": row["saved_at"] or "", "dismissed_at": "", "review_status": "reviewed"}
    elif action == "mark_reviewed":
        next_status = "reviewed" if row["review_status"] in ("pending", "dismissed") else row["review_status"]
        db.execute(
            "UPDATE organization_activity_matches SET reviewed_at = ?, review_status = ?, dismissed_at = '', updated_at = ? WHERE id = ?",
            (now, next_status, now, match_id),
        )
        result = {"saved_at": row["saved_at"] or "", "dismissed_at": "", "review_status": next_status}
    else:
        return jsonify({"error": "invalid action"}), 400
    db.commit()
    result.update({"ok": True, "action": action})
    return jsonify(result)


@app.route("/api/matches/<int:match_id>/create-idea", methods=["POST"])
def api_create_idea_from_match(match_id):
    db = get_db()
    row = db.execute(
        """
        SELECT m.*, ga.title AS activity_title, ga.description AS activity_description,
               ga.category, ga.source_name, ga.source_url, ga.published_at
        FROM organization_activity_matches m
        JOIN global_activities ga ON ga.id = m.activity_id
        WHERE m.id = ?
        """,
        (match_id,),
    ).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    org_id = row["org_id"]
    err = require_org_access(org_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}

    if row["content_idea_id"]:
        existing = db.execute(
            "SELECT id FROM content_ideas WHERE id = ? AND org_id = ?",
            (row["content_idea_id"], org_id),
        ).fetchone()
        if existing:
            return jsonify({"ok": True, "idea_id": existing["id"], "already": True})

    existing = db.execute(
        "SELECT id FROM content_ideas WHERE org_id = ? AND intelligence_match_id = ?",
        (org_id, match_id),
    ).fetchone()
    if existing:
        db.execute(
            "UPDATE organization_activity_matches SET content_idea_id = ?, content_opportunity = 1, updated_at = ? WHERE id = ?",
            (existing["id"], datetime.utcnow().isoformat(), match_id),
        )
        db.commit()
        return jsonify({"ok": True, "idea_id": existing["id"], "already": True})

    title = (data.get("title") or "").strip() or f"Idea: {row['activity_title']}"
    notes = data.get("notes", "")
    source_note = f"Derived from global development: {row['activity_title']} ({row['source_name']})"
    if row["source_url"]:
        source_note += f" - {row['source_url']}"
    notes = (notes + "\n" + source_note).strip() if notes else source_note
    platform_id, platform_err = _validate_platform(db, org_id, data.get("platform_id"))
    if platform_err:
        return platform_err
    values = {
        "org_id": org_id,
        "title": title,
        "description": data.get("description") or (row["activity_description"] or "")[:500],
        "concept": data.get("concept", ""),
        "content_angle": data.get("content_angle", ""),
        "objective": data.get("objective", ""),
        "pillar": data.get("pillar") or row["category"] or "",
        "status": "idea",
        "priority": data.get("priority") or ("high" if (row["relevance_score"] or 0) >= 70 else "medium"),
        "platform_id": platform_id,
        "format": data.get("format", ""),
        "target_audience": data.get("target_audience", ""),
        "campaign": data.get("campaign", ""),
        "tags": data.get("tags", ""),
        "target_date": data.get("target_date", ""),
        "source_date": date.today().isoformat(),
        "notes": notes,
        "source_kind": "intelligence",
        "source_id": match_id,
        "source_title": row["activity_title"] or "",
        "source_name": row["source_name"] or "",
        "source_url": row["source_url"] or "",
        "intelligence_match_id": match_id,
        "updated_at": datetime.utcnow().isoformat(),
    }
    columns = ", ".join(values.keys())
    placeholders = ", ".join(["?"] * len(values))
    try:
        cur = db.execute(
            f"INSERT INTO content_ideas ({columns}) VALUES ({placeholders})",
            list(values.values()),
        )
    except sqlite3.IntegrityError:
        existing = db.execute(
            "SELECT id FROM content_ideas WHERE org_id = ? AND intelligence_match_id = ?",
            (org_id, match_id),
        ).fetchone()
        if not existing:
            raise
        return jsonify({"ok": True, "idea_id": existing["id"], "already": True})
    now = datetime.utcnow().isoformat()
    db.execute(
        """
        UPDATE organization_activity_matches
        SET content_opportunity = 1, review_status = 'accepted', content_idea_id = ?,
            reviewed_at = ?, saved_at = COALESCE(NULLIF(saved_at, ''), ?), updated_at = ?
        WHERE id = ?
        """,
        (cur.lastrowid, now, now, now, match_id),
    )
    db.commit()
    return jsonify({"ok": True, "idea_id": cur.lastrowid, "idea": _idea_row(db, org_id, cur.lastrowid)})


# ============================================================
# Phase 5: Content Intelligence - Opportunities & Idea Selection
# ============================================================

def _generate_opportunities(org_id):
    """Build content opportunities from accepted/high-relevance matches and company activities."""
    db = get_db()
    opportunities = []

    # From high/medium relevance accepted matches
    matches = db.execute(
        """
        SELECT m.*, ga.title, ga.description, ga.category, ga.source_name, ga.source_url,
               ga.published_at
        FROM organization_activity_matches m
        JOIN global_activities ga ON ga.id = m.activity_id
        WHERE m.org_id = ? AND ga.status = 'active'
          AND m.relevance_level IN ('high','medium')
          AND m.review_status IN ('accepted','reviewed')
        ORDER BY m.relevance_score DESC
        LIMIT 30
        """,
        (org_id,),
    ).fetchall()
    for m in matches:
        opportunities.append({
            "source_type": "global_development",
            "source_id": m["activity_id"],
            "title": f"Content idea: {m['title']}",
            "description": (m["description"] or "")[:300],
            "relevance_score": m["relevance_score"],
            "impact_type": m["impact_type"],
            "source_name": m["source_name"],
            "source_url": m["source_url"],
        })

    # From shareable company activities
    activities = db.execute(
        "SELECT * FROM company_activities WHERE org_id = ? AND shareable = 1 AND status IN ('upcoming','active') ORDER BY priority DESC, created_at DESC LIMIT 20",
        (org_id,),
    ).fetchall()
    for a in activities:
        opportunities.append({
            "source_type": "company_activity",
            "source_id": a["id"],
            "title": f"Company update: {a['title']}",
            "description": (a["description"] or "")[:300],
            "relevance_score": 80,
            "impact_type": "opportunity",
            "source_name": "Company Activity",
            "source_url": "",
        })

    return opportunities


@app.route("/api/orgs/<int:org_id>/content-opportunities", methods=["GET"])
def api_list_content_opportunities(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    # Persist opportunities into content_opportunities table (dedup by title+source_type+source_id)
    opps = _generate_opportunities(org_id)
    now = datetime.utcnow().isoformat()
    for o in opps:
        existing = db.execute(
            "SELECT id FROM content_opportunities WHERE org_id = ? AND source_type = ? AND source_id = ?",
            (org_id, o["source_type"], o["source_id"]),
        ).fetchone()
        if not existing:
            db.execute(
                """
                INSERT INTO content_opportunities
                (org_id, title, description, source_type, source_id, relevance_score, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?)
                """,
                (org_id, o["title"], o["description"], o["source_type"], o["source_id"],
                 o["relevance_score"], now, now),
            )
    db.commit()
    rows = db.execute(
        "SELECT * FROM content_opportunities WHERE org_id = ? ORDER BY relevance_score DESC, created_at DESC",
        (org_id,),
    ).fetchall()
    return jsonify({"ok": True, "opportunities": [dict(r) for r in rows]})


@app.route("/api/opportunities/<int:opp_id>/create-idea", methods=["POST"])
def api_create_idea_from_opportunity(opp_id):
    db = get_db()
    row = db.execute("SELECT org_id, title, description, pillar FROM content_opportunities WHERE id = ?", (opp_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or row["title"] or "").strip()
    pillar = data.get("pillar", row["pillar"] or "")
    notes = data.get("notes", row["description"] or "")
    db.execute(
        "INSERT INTO content_ideas (org_id, title, pillar, status, source_date, notes) VALUES (?, ?, ?, 'idea', ?, ?)",
        (row["org_id"], title, pillar, date.today().isoformat(), notes),
    )
    db.execute(
        "UPDATE content_opportunities SET status = 'converted', updated_at = ? WHERE id = ?",
        (datetime.utcnow().isoformat(), opp_id),
    )
    db.commit()
    return jsonify({"ok": True})


def _select_content_idea(org_id, preference="balanced"):
    """Select a content idea using priority: campaign/time-sensitive > high-relevance dev > active project > existing idea > weekly plan > evergreen."""
    db = get_db()
    # 1. Approved/published campaign ideas (status = 'approved')
    row = db.execute(
        "SELECT id, title, pillar, notes FROM content_ideas WHERE org_id = ? AND status = 'approved' ORDER BY created_at DESC LIMIT 1",
        (org_id,),
    ).fetchone()
    if row:
        return {"source": "campaign", "id": row["id"], "title": row["title"], "pillar": row["pillar"], "notes": row["notes"]}

    # 2. High-relevance accepted match (already an opportunity)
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
        return {"source": "global_development", "id": row["id"], "title": row["title"], "pillar": row["pillar"], "notes": row["notes"]}

    # 3. Existing non-used idea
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
        return {"source": "existing_idea", "id": row["id"], "title": row["title"], "pillar": row["pillar"], "notes": row["notes"]}

    # 4. Weekly plan core idea for today
    dow = date.today().strftime("%a")
    wp = db.execute("SELECT core_idea FROM weekly_plan WHERE org_id = ? AND day_of_week = ?", (org_id, dow)).fetchone()
    if wp and wp["core_idea"]:
        return {"source": "weekly_plan", "id": None, "title": wp["core_idea"], "pillar": "", "notes": ""}

    # 5. Evergreen fallback
    return {"source": "evergreen", "id": None, "title": "Industry insight", "pillar": "", "notes": ""}


def _record_idea_usage(org_id, idea_id, task_date, platform_id):
    db = get_db()
    db.execute(
        "INSERT INTO content_idea_usage (org_id, idea_id, task_date, platform_id, used_at) VALUES (?, ?, ?, ?, ?)",
        (org_id, idea_id, task_date, platform_id, datetime.utcnow().isoformat()),
    )
    db.commit()


@app.route("/api/orgs/<int:org_id>/content-opportunities/select-idea", methods=["POST"])
def api_select_idea(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    preference = data.get("preference", "balanced")
    idea = _select_content_idea(org_id, preference)
    return jsonify({"ok": True, "idea": idea})


# ============================================================
# Phase 6/7: Content Generation - Calendar Integration API
# ============================================================

@app.route("/api/task/<int:task_id>/generate", methods=["POST"])
def api_generate_content(task_id):
    db = get_db()
    task = db.execute(
        """
        SELECT dt.id, dt.org_id, dt.task_date, dt.platform_id, dt.idea_id, dt.content, dt.status,
               p.name AS platform_name
        FROM daily_tasks dt
        JOIN platforms p ON p.id = dt.platform_id
        WHERE dt.id = ? AND dt.deleted = 0
        """,
        (task_id,),
    ).fetchone()
    if not task:
        return jsonify({"error": "task not found"}), 404
    org_id = task["org_id"]
    err = require_org_access(org_id)
    if err:
        return err

    settings = db.execute(
        "SELECT max_generations_per_day FROM generation_settings WHERE org_id = ?", (org_id,)
    ).fetchone()
    limit = settings["max_generations_per_day"] if settings else 10
    if limit and limit > 0:
        used = db.execute(
            "SELECT COUNT(*) AS c FROM content_generation_history WHERE org_id = ? AND substr(created_at, 1, 10) = ?",
            (org_id, datetime.utcnow().date().isoformat()),
        ).fetchone()["c"]
        if used >= limit:
            return jsonify({
                "error": "daily generation limit reached",
                "limit": limit,
                "used": used,
            }), 429

    data = request.get_json(silent=True) or {}
    preference = data.get("preference")
    idea_title = data.get("idea_title")

    result = generate_content(
        db,
        org_id,
        task_id,
        task["task_date"],
        task["platform_id"],
        task["platform_name"],
        preference=preference,
        idea_override=idea_title,
        idea_id=task["idea_id"],
    )
    return jsonify(result)


@app.route("/api/task/<int:task_id>/revisions", methods=["POST"])
def api_create_manual_revision(task_id):
    db = get_db()
    task = db.execute(
        """
        SELECT org_id, task_date, platform_id, status, title, content, link, notes
        FROM daily_tasks WHERE id = ? AND deleted = 0
        """,
        (task_id,),
    ).fetchone()
    if not task:
        return jsonify({"error": "task not found"}), 404
    err = require_org_access(task["org_id"])
    if err:
        return err
    data = request.get_json(silent=True) or {}
    description = (data.get("description") or "").strip()
    next_row = db.execute(
        "SELECT COALESCE(MAX(generation_version), 0) AS v FROM content_generation_history WHERE task_id = ?",
        (task_id,),
    ).fetchone()
    version = (next_row["v"] if next_row else 0) + 1
    now = datetime.utcnow().isoformat()
    snapshot = {
        "manual_revision": True,
        "description": description or f"Manual revision v{version}",
        "status": task["status"],
    }
    content = {
        "main_content": task["content"] or "",
        "title": task["title"] or "",
        "link": task["link"] or "",
        "notes": task["notes"] or "",
    }
    db.execute(
        """
        INSERT INTO content_generation_history
        (org_id, task_id, task_date, platform_id, generation_version, context_snapshot,
         generated_content, platform_fields, warnings, quality_score, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            task["org_id"], task_id, task["task_date"], task["platform_id"], version,
            json.dumps(snapshot), json.dumps(content), "{}", "[]", None, now,
        ),
    )
    db.commit()
    return jsonify({"ok": True, "version": version})


@app.route("/api/task/<int:task_id>/generation-history", methods=["GET"])
def api_generation_history(task_id):
    db = get_db()
    task = db.execute("SELECT org_id FROM daily_tasks WHERE id = ? AND deleted = 0", (task_id,)).fetchone()
    if not task:
        return jsonify({"error": "task not found"}), 404
    err = require_org_access(task["org_id"])
    if err:
        return err
    rows = get_generation_history(db, task_id)
    return jsonify({"ok": True, "history": rows})


@app.route("/api/generation-history/<int:history_id>/restore", methods=["POST"])
def api_restore_generation(history_id):
    db = get_db()
    data = request.get_json(silent=True) or {}
    task_id = data.get("task_id")
    if not task_id:
        return jsonify({"error": "task_id required"}), 400
    try:
        task_id = int(task_id)
    except (TypeError, ValueError):
        return jsonify({"error": "invalid task_id"}), 400
    history_row = db.execute(
        "SELECT org_id FROM content_generation_history WHERE id = ?", (history_id,)
    ).fetchone()
    if not history_row:
        return jsonify({"error": "history not found"}), 404
    err = require_org_access(history_row["org_id"])
    if err:
        return err
    restored = restore_generation(db, history_id, task_id)
    if not restored:
        return jsonify({"error": "history not found"}), 404
    return jsonify({"ok": True, "restored": restored})


# ============================================================
# Phase 7/8: UI Pages for new sections
# ============================================================

@app.route("/org/<int:org_id>/intelligence")
def intelligence(org_id):
    db = get_db()
    if not db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone():
        return redirect(url_for("index"))
    session["org_id"] = org_id
    orgs = db.execute("SELECT * FROM organizations ORDER BY name").fetchall()
    current = db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    matches = db.execute(
        """
        SELECT m.id, m.activity_id, m.relevance_score, m.relevance_level, m.match_reason,
               m.matched_keywords, m.review_status, m.impact_type, m.content_opportunity,
               m.saved_at, m.dismissed_at, m.reviewed_at, m.content_idea_id,
               ga.title, ga.description, ga.category, ga.source_name, ga.source_url,
               ga.published_at, ga.discovered_at, ga.event_date, ga.country, ga.subcategory
        FROM organization_activity_matches m
        JOIN global_activities ga ON ga.id = m.activity_id
        WHERE m.org_id = ? AND ga.status = 'active'
        ORDER BY m.relevance_score DESC, ga.published_at DESC
        LIMIT 250
        """,
        (org_id,),
    ).fetchall()
    metrics = db.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN relevance_level = 'high' THEN 1 ELSE 0 END) AS high,
               SUM(CASE WHEN relevance_level = 'medium' THEN 1 ELSE 0 END) AS medium,
               SUM(CASE WHEN review_status = 'pending' AND COALESCE(dismissed_at, '') = '' THEN 1 ELSE 0 END) AS pending,
               SUM(CASE WHEN COALESCE(saved_at, '') != '' THEN 1 ELSE 0 END) AS saved,
               SUM(CASE WHEN COALESCE(dismissed_at, '') != '' THEN 1 ELSE 0 END) AS dismissed,
               SUM(CASE WHEN content_idea_id IS NOT NULL THEN 1 ELSE 0 END) AS converted
        FROM organization_activity_matches WHERE org_id = ?
        """,
        (org_id,),
    ).fetchone()
    watch_rows = db.execute(
        "SELECT * FROM company_watch_topics WHERE org_id = ? AND active = 1 ORDER BY priority DESC, topic",
        (org_id,),
    ).fetchall()
    watch_topics = []
    seen_topics = set()
    for row in watch_rows:
        topic = dict(row)
        key = (topic.get("topic") or "").strip().lower()
        if not key or key in seen_topics:
            continue
        seen_topics.add(key)
        watch_topics.append(topic)
    platforms = db.execute(
        "SELECT id, name, format, tier FROM platforms WHERE org_id = ? AND active = 1 ORDER BY tier, name",
        (org_id,),
    ).fetchall()
    return render_template(
        "intelligence.html",
        orgs=orgs, current_org=current, org_id=org_id,
        matches=[dict(r) for r in matches],
        metrics={k: (v or 0) for k, v in dict(metrics).items()},
        watch_topics=watch_topics,
        platforms=[dict(r) for r in platforms],
    )


@app.route("/org/<int:org_id>/knowledge")
def knowledge(org_id):
    db = get_db()
    if not db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone():
        return redirect(url_for("index"))
    session["org_id"] = org_id
    orgs = db.execute("SELECT * FROM organizations ORDER BY name").fetchall()
    current = db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    profile_row = db.execute("SELECT * FROM company_profiles WHERE org_id = ?", (org_id,)).fetchone()
    profile = dict(profile_row) if profile_row else None
    context = [
        dict(r) for r in db.execute(
            "SELECT * FROM company_context WHERE org_id = ? ORDER BY COALESCE(updated_at, created_at) DESC",
            (org_id,),
        ).fetchall()
    ]
    activities = [
        dict(r) for r in db.execute(
            "SELECT * FROM company_activities WHERE org_id = ? ORDER BY COALESCE(updated_at, created_at) DESC",
            (org_id,),
        ).fetchall()
    ]
    social = [
        dict(r) for r in db.execute(
            "SELECT * FROM company_social_profiles WHERE org_id = ? ORDER BY platform",
            (org_id,),
        ).fetchall()
    ]
    documents = [
        _serialize_document(r)
        for r in db.execute(
            _doc_select_sql() + " WHERE org_id = ? ORDER BY updated_at DESC, created_at DESC",
            (org_id,),
        ).fetchall()
    ]
    pillars = [
        dict(r) for r in db.execute(
            "SELECT * FROM company_content_pillars WHERE org_id = ? ORDER BY pillar_type DESC, sort_order, name",
            (org_id,),
        ).fetchall()
    ]
    watch = [
        dict(r) for r in db.execute(
            "SELECT * FROM company_watch_topics WHERE org_id = ? ORDER BY created_at DESC",
            (org_id,),
        ).fetchall()
    ]
    activity_sources = [
        dict(r) for r in db.execute(
            "SELECT id, name, source_type, url, active, last_collected, last_successful FROM activity_sources ORDER BY name"
        ).fetchall()
    ]

    items = []
    for doc in documents:
        tags = [tag.strip() for tag in (doc.get("tags") or "").split(",") if tag.strip()]
        items.append({
            "id": f"doc-{doc['id']}",
            "kind": "document",
            "record_id": doc["id"],
            "title": doc["title"],
            "description": doc.get("description") or "",
            "category": doc.get("category") or "Custom Knowledge",
            "source": doc.get("source_name") or "Uploaded document",
            "source_url": doc.get("source_url") or "",
            "status": doc.get("extraction_status") or "pending",
            "tags": tags,
            "file_type": doc.get("file_type") or "",
            "file_size": doc.get("file_size") or 0,
            "created_at": doc.get("created_at") or "",
            "updated_at": doc.get("updated_at") or doc.get("created_at") or "",
            "text_preview": doc.get("text_preview") or "",
        })
    for ctx in context:
        items.append({
            "id": f"context-{ctx['id']}",
            "kind": "context",
            "record_id": ctx["id"],
            "title": ctx.get("title") or "Untitled context",
            "description": ctx.get("description") or "",
            "category": "Market Research",
            "source": ctx.get("source") or "Company context",
            "status": ctx.get("status") or "active",
            "tags": [ctx.get("category")] if ctx.get("category") else [],
            "created_at": ctx.get("created_at") or "",
            "updated_at": ctx.get("updated_at") or ctx.get("created_at") or "",
        })
    for activity in activities:
        items.append({
            "id": f"activity-{activity['id']}",
            "kind": "activity",
            "record_id": activity["id"],
            "title": activity.get("title") or "Untitled activity",
            "description": activity.get("description") or "",
            "category": "Market Research",
            "source": activity.get("source") or "Company activity",
            "status": activity.get("status") or "upcoming",
            "tags": [activity.get("activity_type")] if activity.get("activity_type") else [],
            "created_at": activity.get("created_at") or "",
            "updated_at": activity.get("updated_at") or activity.get("created_at") or "",
        })
    for pillar in pillars:
        items.append({
            "id": f"pillar-{pillar['id']}",
            "kind": "pillar",
            "record_id": pillar["id"],
            "title": pillar.get("name") or "Untitled pillar",
            "description": pillar.get("description") or "",
            "category": "Content Strategy",
            "source": "Content pillar",
            "status": "active" if pillar.get("active") else "paused",
            "tags": [pillar.get("pillar_type")] if pillar.get("pillar_type") else [],
            "created_at": pillar.get("created_at") or "",
            "updated_at": pillar.get("updated_at") or pillar.get("created_at") or "",
        })
    for topic in watch:
        items.append({
            "id": f"watch-{topic['id']}",
            "kind": "watch",
            "record_id": topic["id"],
            "title": topic.get("topic") or "Untitled watch topic",
            "description": topic.get("keywords") or "",
            "category": "Content Strategy",
            "source": "Intelligence watch topic",
            "status": "active" if topic.get("active") else "paused",
            "tags": [topic.get("priority")] if topic.get("priority") else [],
            "created_at": topic.get("created_at") or "",
            "updated_at": topic.get("updated_at") or topic.get("created_at") or "",
        })
    for source in social:
        items.append({
            "id": f"social-{source['id']}",
            "kind": "social",
            "record_id": source["id"],
            "title": source.get("platform") or "Social profile",
            "description": source.get("url") or "",
            "category": "Sources",
            "source": "Social profile",
            "source_url": source.get("url") or "",
            "status": source.get("verification_status") or "unchecked",
            "tags": [],
            "created_at": source.get("created_at") or "",
            "updated_at": source.get("last_checked") or source.get("updated_at") or source.get("created_at") or "",
        })
    approved_content = [
        dict(r) for r in db.execute(
            "SELECT * FROM content_knowledge WHERE org_id = ? ORDER BY created_at DESC, id DESC",
            (org_id,),
        ).fetchall()
    ]
    for entry in approved_content:
        tags = [tag.strip() for tag in (entry.get("tags") or "").split(",") if tag.strip()]
        content = entry.get("content") or ""
        items.append({
            "id": f"approved-{entry['id']}",
            "kind": "approved",
            "record_id": entry["id"],
            "title": entry.get("title") or "Approved content",
            "description": content[:300],
            "category": "Approved Content",
            "source": entry.get("platform") or "Completed content",
            "status": "approved",
            "tags": tags,
            "created_at": entry.get("created_at") or "",
            "updated_at": entry.get("updated_at") or entry.get("created_at") or "",
            "text_preview": content[:300],
        })

    if profile:
        profile_fields = [
            ("Organization Profile", "Organization profile", profile.get("company_name") or current["name"],
             profile.get("company_description") or profile.get("industry") or "",
             ["company_name", "industry", "website", "company_description", "country", "city", "operating_region", "contact_email", "contact_phone"]),
            ("Products & Services", "Products & services", "Products & services",
             " · ".join(v for v in [profile.get("products"), profile.get("services")] if v),
             ["products", "services"]),
            ("Target Audience", "Target audience", "Target audience",
             " · ".join(v for v in [profile.get("target_audience"), profile.get("customer_demographics")] if v),
             ["target_audience", "customer_demographics"]),
            ("Brand Guidelines", "Brand guidelines", "Brand guidelines",
             " · ".join(v for v in [profile.get("brand_voice"), profile.get("communication_style"), profile.get("brand_positioning")] if v),
             ["brand_voice", "communication_style", "brand_positioning", "brand_guidelines", "preferred_terminology", "brand_primary_color"]),
            ("Competitors", "Competitors", "Competitors", profile.get("competitors") or "",
             ["competitors"]),
        ]
        for category, label, title, description, fields in profile_fields:
            if category != "Organization Profile" and not any(profile.get(field) for field in fields):
                continue
            items.append({
                "id": f"profile-{category.lower().replace(' ', '-').replace('&', 'and')}",
                "kind": "profile",
                "record_id": profile["id"],
                "title": title or label,
                "description": description or "",
                "category": category,
                "source": "Organization profile",
                "status": "complete" if sum(1 for field in fields if profile.get(field)) >= max(1, len(fields) // 2) else "incomplete",
                "tags": [label],
                "created_at": profile.get("created_at") or "",
                "updated_at": profile.get("updated_at") or profile.get("created_at") or "",
            })

    items.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)

    def _item_dt(item):
        try:
            return datetime.fromisoformat(str(item.get("updated_at") or "").replace("Z", "+00:00").replace(" ", "T"))
        except (TypeError, ValueError):
            return datetime.min

    now = datetime.now()
    recent_cutoff = now - timedelta(days=7)
    recently_updated = sum(1 for item in items if _item_dt(item) >= recent_cutoff)

    suggested_categories = [
        "Organization Profile", "Products & Services", "Target Audience",
        "Brand Guidelines", "Competitors", "Content Strategy",
        "Market Research", "Custom Knowledge", "Sources", "Approved Content",
    ]
    category_counts = {}
    for item in items:
        category_counts[item["category"]] = category_counts.get(item["category"], 0) + 1
    categories = [
        {"name": name, "count": category_counts.get(name, 0)}
        for name in suggested_categories
    ]
    for name, count in category_counts.items():
        if name not in suggested_categories:
            categories.append({"name": name, "count": count})

    knowledge_sources = (
        len(context) + len(activities) + len(social) + len(watch) + len(pillars)
        + (1 if profile else 0)
    )
    storage_bytes = sum((doc.get("file_size") or 0) for doc in documents)
    profile_key_fields = [
        "company_name", "industry", "website", "company_description", "country", "city",
        "target_audience", "products", "services", "brand_voice", "brand_guidelines",
        "competitors", "industry_keywords",
    ]
    profile_complete = (
        sum(1 for field in profile_key_fields if profile.get(field)) / len(profile_key_fields)
        if profile else 0
    )

    return render_template(
        "knowledge.html",
        orgs=orgs, current_org=current, org_id=org_id,
        profile=profile,
        context=context,
        activities=activities,
        social=social,
        documents=documents,
        pillars=pillars,
        watch=watch,
        activity_sources=activity_sources,
        knowledge_items=items,
        knowledge_categories=categories,
        metrics={
            "documents": len(documents),
            "sources": knowledge_sources,
            "profiles": 1 if profile else 0,
            "recently_updated": recently_updated,
            "storage_bytes": storage_bytes,
            "storage_label": _format_bytes(storage_bytes),
            "items": len(items),
        },
        profile_completeness=round(profile_complete * 100),
        document_categories=list(dict.fromkeys(
            suggested_categories + [doc.get("category") for doc in documents if doc.get("category")]
        )),
    )


@app.route("/org/<int:org_id>/settings")
def settings_page(org_id):
    db = get_db()
    org = db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    if not org:
        return redirect(url_for("index"))
    session["org_id"] = org_id
    settings = _generation_settings_payload(db, org_id)
    profile_row = db.execute("SELECT * FROM company_profiles WHERE org_id = ?", (org_id,)).fetchone()
    profile = dict(profile_row) if profile_row else {}
    counts = {}
    for key, table in (("platforms", "platforms"), ("tasks", "daily_tasks"), ("ideas", "content_ideas")):
        sql = f"SELECT COUNT(*) AS c FROM {table} WHERE org_id = ?"
        if key == "tasks":
            sql += " AND deleted = 0"
        counts[key] = db.execute(sql, (org_id,)).fetchone()["c"]
    counts["documents"] = db.execute(
        "SELECT COUNT(*) AS c FROM company_documents WHERE org_id = ?", (org_id,)
    ).fetchone()["c"]
    storage_bytes = db.execute(
        "SELECT COALESCE(SUM(file_size), 0) AS c FROM company_documents WHERE org_id = ?",
        (org_id,),
    ).fetchone()["c"]
    counts["storage_bytes"] = storage_bytes
    counts["storage_label"] = _format_bytes(storage_bytes)
    counts["social_profiles"] = db.execute(
        "SELECT COUNT(*) AS c FROM company_social_profiles WHERE org_id = ?", (org_id,)
    ).fetchone()["c"]
    counts["watch_topics"] = db.execute(
        "SELECT COUNT(*) AS c FROM company_watch_topics WHERE org_id = ? AND active = 1", (org_id,)
    ).fetchone()["c"]
    platforms = [
        dict(r) for r in db.execute(
            """
            SELECT id, name, format, frequency, best_time, tier, active
            FROM platforms WHERE org_id = ? ORDER BY active DESC, tier, name, format
            """,
            (org_id,),
        ).fetchall()
    ]
    social = [
        dict(r) for r in db.execute(
            """
            SELECT id, platform, url, verification_status, last_checked, http_status
            FROM company_social_profiles WHERE org_id = ? ORDER BY platform
            """,
            (org_id,),
        ).fetchall()
    ]
    activity_sources = [
        dict(r) for r in db.execute(
            """
            SELECT id, name, source_type, url, active, last_collected, last_successful, error_count
            FROM activity_sources ORDER BY active DESC, name
            """
        ).fetchall()
    ]
    pillars = [
        dict(r) for r in db.execute(
            "SELECT * FROM company_content_pillars WHERE org_id = ? ORDER BY sort_order, name",
            (org_id,),
        ).fetchall()
    ]

    recent_activity = []
    for doc in db.execute(
        """
        SELECT id, title, original_filename, extraction_status, updated_at, created_at
        FROM company_documents WHERE org_id = ? ORDER BY updated_at DESC, created_at DESC LIMIT 5
        """,
        (org_id,),
    ).fetchall():
        recent_activity.append({
            "kind": "document",
            "title": doc["title"] or doc["original_filename"] or "Document",
            "detail": f"Document · {doc['extraction_status']}",
            "timestamp": doc["updated_at"] or doc["created_at"],
        })
    for context_row in db.execute(
        """
        SELECT id, title, category, updated_at, created_at
        FROM company_context WHERE org_id = ? ORDER BY COALESCE(updated_at, created_at) DESC LIMIT 4
        """,
        (org_id,),
    ).fetchall():
        recent_activity.append({
            "kind": "context",
            "title": context_row["title"],
            "detail": f"Context · {context_row['category'] or 'Uncategorized'}",
            "timestamp": context_row["updated_at"] or context_row["created_at"],
        })
    for idea in db.execute(
        """
        SELECT id, title, status, updated_at, created_at
        FROM content_ideas WHERE org_id = ? ORDER BY COALESCE(NULLIF(updated_at, ''), created_at) DESC LIMIT 4
        """,
        (org_id,),
    ).fetchall():
        recent_activity.append({
            "kind": "idea",
            "title": idea["title"],
            "detail": f"Idea · {idea['status']}",
            "timestamp": idea["updated_at"] or idea["created_at"],
        })
    for task in db.execute(
        """
        SELECT dt.id, dt.title, dt.status, dt.created_at, p.name AS platform
        FROM daily_tasks dt JOIN platforms p ON p.id = dt.platform_id
        WHERE dt.org_id = ? AND dt.deleted = 0 ORDER BY dt.created_at DESC LIMIT 3
        """,
        (org_id,),
    ).fetchall():
        recent_activity.append({
            "kind": "content",
            "title": task["title"] or f"{task['platform']} content",
            "detail": f"Content · {task['status']}",
            "timestamp": task["created_at"],
        })
    for item in recent_activity:
        item["timestamp_label"] = _pretty_timestamp(item.get("timestamp"))

    def _activity_sort(item):
        try:
            return datetime.fromisoformat(str(item.get("timestamp") or "").replace(" ", "T"))
        except (TypeError, ValueError):
            return datetime.min

    recent_activity.sort(key=_activity_sort, reverse=True)
    recent_activity = recent_activity[:10]

    orgs = db.execute("SELECT * FROM organizations ORDER BY name").fetchall()
    server_timezone = datetime.now().astimezone().tzname() or "Local"
    return render_template(
        "settings.html",
        orgs=orgs,
        current_org=org,
        org_id=org_id,
        settings=settings,
        counts=counts,
        profile=profile,
        platforms=platforms,
        social=social,
        activity_sources=activity_sources,
        pillars=pillars,
        recent_activity=recent_activity,
        server_timezone=server_timezone,
        app_version=_read_local_version(),
        performance_integration=_performance_integration_payload(db, org_id),
    )


# ---------- Task performance, boosts and client reports ----------

PERFORMANCE_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
PERFORMANCE_MAX_IMAGE_BYTES = 8 * 1024 * 1024
PERFORMANCE_STALE_SECONDS = 30 * 60
PERFORMANCE_POST_END_DAYS = 7
PERFORMANCE_TARGET_METRICS = {
    "spend", "impressions", "reach", "clicks", "link_clicks", "reactions",
    "comments", "shares", "saves", "video_views", "messages_started",
    "whatsapp_conversations", "leads", "conversions", "revenue", "engagements",
}
PERFORMANCE_ENTRY_NUMERIC_FIELDS = (
    "spend", "impressions", "reach", "clicks", "link_clicks", "reactions",
    "comments", "shares", "saves", "video_views", "messages_started",
    "whatsapp_conversations", "leads", "conversions", "revenue",
)
PERFORMANCE_ENTRY_FLOAT_FIELDS = {"spend", "revenue"}


def _truthy(value):
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _safe_brand_color(value, fallback):
    text = str(value or "").strip()
    if re.match(r"^#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$", text):
        return text
    return fallback


def _performance_integration(db, org_id, provider="meta"):
    return db.execute(
        "SELECT * FROM performance_integrations WHERE org_id = ? AND provider = ?",
        (org_id, provider),
    ).fetchone()


def _performance_token(integration):
    if not integration:
        return ""
    return decrypt_api_key(app.config["SECRET_KEY"], integration["access_token"] or "")


def _performance_integration_payload(db, org_id, provider="meta"):
    row = _performance_integration(db, org_id, provider)
    if not row:
        return {
            "provider": provider, "connected": False, "account_id": "",
            "account_name": "", "currency": "", "token_hint": "",
            "last_checked_at": "", "last_sync_at": "", "last_error": "",
        }
    return {
        "provider": row["provider"],
        "connected": bool(_performance_token(row)),
        "account_id": row["account_id"] or "",
        "account_name": row["account_name"] or "",
        "currency": row["currency"] or "",
        "token_hint": row["token_hint"] or "",
        "last_checked_at": row["last_checked_at"] or "",
        "last_sync_at": row["last_sync_at"] or "",
        "last_error": row["last_error"] or "",
    }


def _task_performance_row(db, task_id):
    return db.execute(
        """
        SELECT dt.id, dt.org_id, dt.task_date, dt.status, dt.title, dt.content,
               dt.link, dt.notes, dt.platform_id, p.name AS platform_name,
               p.format AS platform_format, p.tier AS platform_tier,
               ci.pillar AS idea_pillar, ci.campaign AS idea_campaign
        FROM daily_tasks dt
        JOIN platforms p ON p.id = dt.platform_id
        LEFT JOIN content_ideas ci ON ci.id = dt.idea_id
        WHERE dt.id = ? AND dt.deleted = 0
        """,
        (task_id,),
    ).fetchone()


def _task_boost_profile_row(db, task_id):
    return db.execute("SELECT * FROM task_boost_profiles WHERE task_id = ?", (task_id,)).fetchone()


def _task_perf_entries(db, task_id):
    return db.execute(
        """
        SELECT * FROM task_performance_entries
        WHERE task_id = ?
        ORDER BY COALESCE(NULLIF(entry_date, ''), substr(recorded_at, 1, 10)) DESC, id DESC
        """,
        (task_id,),
    ).fetchall()


def _task_perf_daily(db, task_id):
    return db.execute(
        "SELECT * FROM task_performance_daily WHERE task_id = ? ORDER BY metric_date, placement, id",
        (task_id,),
    ).fetchall()


def _task_perf_images(db, task_id, include_only=False):
    clause = " AND include_in_report = 1" if include_only else ""
    return db.execute(
        f"SELECT * FROM task_performance_images WHERE task_id = ?{clause} ORDER BY uploaded_at, id",
        (task_id,),
    ).fetchall()


def _serialize_performance_entry(row):
    payload = {
        "id": row["id"], "task_id": row["task_id"],
        "recorded_at": row["recorded_at"] or "", "entry_date": row["entry_date"] or "",
        "notes": row["notes"] or "", "source": "manual",
        "engagements": row["engagements"] or 0,
    }
    for field in PERFORMANCE_ENTRY_NUMERIC_FIELDS:
        payload[field] = row[field] if field in row.keys() else None
    return payload


def _parse_timestamp(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone().replace(tzinfo=None)
    return parsed


def _age_seconds(value):
    parsed = _parse_timestamp(value)
    if parsed is None:
        return None
    return (datetime.utcnow() - parsed).total_seconds()


def _performance_sync_due(profile, integration):
    if not profile or not integration:
        return False
    if not (profile["external_ad_id"] or "").strip():
        return False
    if profile["tracking_ended"]:
        return False
    if not _performance_token(integration):
        return False
    age = _age_seconds(profile["last_synced_at"])
    if age is None:
        return True
    if age < PERFORMANCE_STALE_SECONDS:
        return False
    effective = str(profile["api_effective_status"] or "").upper()
    inactive = effective in (
        "PAUSED", "ADSET_PAUSED", "CAMPAIGN_PAUSED", "ARCHIVED",
        "DELETED", "COMPLETED", "DISAPPROVED", "REJECTED",
    )
    if inactive and age > PERFORMANCE_POST_END_DAYS * 86400:
        return False
    return True


def _parse_optional_number(data, field, existing, cast=float):
    if field in data:
        raw = data.get(field)
    elif existing is not None:
        raw = existing[field] if field in existing.keys() else None
    else:
        raw = None
    if raw in (None, ""):
        return None
    try:
        return cast(float(raw))
    except (TypeError, ValueError):
        return None


def _parse_performance_entry_payload(data, existing=None):
    out = {}
    for field in PERFORMANCE_ENTRY_NUMERIC_FIELDS:
        if field in data:
            raw = data.get(field)
        elif existing is not None:
            raw = existing.get(field)
        else:
            raw = None
        if raw in (None, ""):
            out[field] = None
            continue
        try:
            number = float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{field} must be a number")
        if number < 0:
            raise ValueError(f"{field} cannot be negative")
        if field in PERFORMANCE_ENTRY_FLOAT_FIELDS:
            out[field] = round(number, 2)
        else:
            out[field] = int(round(number))
    out["engagements"] = sum(
        out.get(field) or 0 for field in ("reactions", "comments", "shares", "saves")
    )
    raw_date = data.get("entry_date") if "entry_date" in data else (
        existing.get("entry_date") if existing else ""
    )
    if raw_date in (None, ""):
        out["entry_date"] = (
            existing.get("entry_date")
            if existing and existing.get("entry_date")
            else date.today().isoformat()
        )
    else:
        out["entry_date"] = parse_iso_date(str(raw_date), "entry_date").isoformat()
    if "notes" in data:
        notes = str(data.get("notes") or "").strip()
    else:
        notes = str((existing.get("notes") if existing else "") or "").strip()
    out["notes"] = notes[:2000]
    if (
        existing is None and not notes
        and not any(out.get(field) not in (None, 0) for field in PERFORMANCE_ENTRY_NUMERIC_FIELDS)
    ):
        raise ValueError("Add at least one performance value or note")
    return out


def _task_performance_payload(db, task):
    task_id = task["id"]
    org_id = task["org_id"]
    integration = _performance_integration(db, org_id)
    profile = _task_boost_profile_row(db, task_id)
    entries = _task_perf_entries(db, task_id)
    daily_rows = _task_perf_daily(db, task_id)
    image_rows = _task_perf_images(db, task_id)
    snapshot = build_performance_snapshot(entries, daily_rows, profile, integration)
    return {
        "task_id": task_id, "org_id": org_id,
        "report_url": url_for("task_report", org_id=org_id, task_id=task_id),
        "pdf_url": url_for("task_report_pdf", org_id=org_id, task_id=task_id),
        "xlsx_url": url_for("task_report_xlsx", org_id=org_id, task_id=task_id),
        "profile": serialize_boost_profile(profile, integration),
        "integration": _performance_integration_payload(db, org_id),
        "summary": snapshot,
        "entries": [_serialize_performance_entry(row) for row in entries],
        "images": [serialize_image(row) for row in image_rows],
        "sync_due": _performance_sync_due(profile, integration),
    }


@app.route("/api/task/<int:task_id>/performance", methods=["GET", "POST"])
def api_task_performance(task_id):
    db = get_db()
    task = _task_performance_row(db, task_id)
    if not task:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(task["org_id"])
    if err:
        return err
    if request.method == "GET":
        payload = _task_performance_payload(db, task)
        payload["ok"] = True
        return jsonify(payload)
    data = request.get_json(silent=True) or {}
    try:
        entry = _parse_performance_entry_payload(data)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    now = datetime.utcnow().isoformat(timespec="seconds")
    columns = [
        "org_id", "task_id", "recorded_at", "entry_date", "spend", "impressions",
        "reach", "clicks", "link_clicks", "reactions", "comments", "shares", "saves",
        "video_views", "messages_started", "whatsapp_conversations", "leads",
        "conversions", "revenue", "engagements", "notes", "source", "created_at", "updated_at",
    ]
    values = [
        task["org_id"], task_id, now, entry["entry_date"], entry["spend"],
        entry["impressions"], entry["reach"], entry["clicks"], entry["link_clicks"],
        entry["reactions"], entry["comments"], entry["shares"], entry["saves"],
        entry["video_views"], entry["messages_started"], entry["whatsapp_conversations"],
        entry["leads"], entry["conversions"], entry["revenue"], entry["engagements"],
        entry["notes"], "manual", now, now,
    ]
    cur = db.execute(
        f"INSERT INTO task_performance_entries ({', '.join(columns)}) VALUES ({', '.join(['?'] * len(columns))})",
        values,
    )
    db.commit()
    return jsonify({"ok": True, "id": cur.lastrowid, "performance": _task_performance_payload(db, task)})


@app.route("/api/task/<int:task_id>/performance/<int:entry_id>", methods=["POST", "DELETE"])
def api_task_performance_entry(task_id, entry_id):
    db = get_db()
    task = _task_performance_row(db, task_id)
    if not task:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(task["org_id"])
    if err:
        return err
    row = db.execute(
        "SELECT * FROM task_performance_entries WHERE id = ? AND task_id = ? AND org_id = ?",
        (entry_id, task_id, task["org_id"]),
    ).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    if request.method == "DELETE":
        db.execute("DELETE FROM task_performance_entries WHERE id = ?", (entry_id,))
        db.commit()
        return jsonify({"ok": True, "performance": _task_performance_payload(db, task)})
    data = request.get_json(silent=True) or {}
    try:
        entry = _parse_performance_entry_payload(data, existing=dict(row))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    now = datetime.utcnow().isoformat(timespec="seconds")
    updates = {"entry_date": entry["entry_date"], "notes": entry["notes"], "updated_at": now}
    for field in PERFORMANCE_ENTRY_NUMERIC_FIELDS:
        updates[field] = entry[field]
    updates["engagements"] = entry["engagements"]
    set_clause = ", ".join(f"{key} = ?" for key in updates)
    db.execute(
        f"UPDATE task_performance_entries SET {set_clause} WHERE id = ?",
        list(updates.values()) + [entry_id],
    )
    db.commit()
    return jsonify({"ok": True, "performance": _task_performance_payload(db, task)})


@app.route("/api/task/<int:task_id>/boost-profile", methods=["POST"])
def api_task_boost_profile(task_id):
    db = get_db()
    task = _task_performance_row(db, task_id)
    if not task:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(task["org_id"])
    if err:
        return err
    data = request.get_json(silent=True) or {}
    existing = _task_boost_profile_row(db, task_id)

    def pick(key, default=""):
        if key in data:
            return data.get(key)
        if existing is not None and key in existing.keys():
            return existing[key]
        return default

    provider = str(pick("provider", "meta") or "").strip().lower()
    if provider not in ("", "meta"):
        return jsonify({"error": "provider must be meta or blank"}), 400
    ad_id = str(pick("external_ad_id") or "").strip()
    objective = str(pick("objective") or "").strip()[:120]
    start_date = str(pick("start_date") or "").strip()
    end_date = str(pick("end_date") or "").strip()
    try:
        if start_date:
            start_date = parse_iso_date(start_date, "start_date").isoformat()
        if end_date:
            end_date = parse_iso_date(end_date, "end_date").isoformat()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if start_date and end_date and end_date < start_date:
        return jsonify({"error": "end_date cannot be before start_date"}), 400
    budget = _parse_optional_number(data, "budget", existing, float)
    target_value = _parse_optional_number(data, "target_value", existing, float)
    for label, value, raw in (
        ("budget", budget, pick("budget", None)),
        ("target_value", target_value, pick("target_value", None)),
    ):
        if raw not in (None, "") and value is None:
            return jsonify({"error": label + " must be a number"}), 400
        if value is not None and value < 0:
            return jsonify({"error": label + " cannot be negative"}), 400
    target_metric = str(pick("target_metric") or "").strip()
    if target_metric and target_metric not in PERFORMANCE_TARGET_METRICS:
        return jsonify({"error": "invalid target_metric"}), 400
    currency = str(pick("currency") or "").strip().upper()[:8]
    manual_status = str(pick("manual_status") or "").strip().lower()
    if manual_status not in ("", "active", "paused", "ended"):
        return jsonify({"error": "invalid manual_status"}), 400
    tracking_ended = (
        1 if _truthy(data.get("tracking_ended")) else 0
    ) if "tracking_ended" in data else int(existing["tracking_ended"] if existing else 0)
    now = datetime.utcnow().isoformat(timespec="seconds")
    ad_changed = bool(existing) and (
        ad_id != (existing["external_ad_id"] or "")
        or provider != (existing["provider"] or "")
    )
    manual_changed = (not existing) or manual_status != (existing["manual_status"] or "")
    manual_set_at = now if (manual_changed and manual_status) else (
        existing["manual_status_set_at"] if existing else ""
    )
    values = {
        "provider": provider, "external_ad_id": ad_id, "objective": objective,
        "start_date": start_date, "end_date": end_date, "budget": budget,
        "currency": currency, "target_metric": target_metric,
        "target_value": target_value, "manual_status": manual_status,
        "manual_status_set_at": manual_set_at, "tracking_ended": tracking_ended,
        "updated_at": now,
    }
    if existing:
        values.update({
            "api_effective_status": "" if ad_changed else existing["api_effective_status"],
            "api_status_checked_at": "" if ad_changed else existing["api_status_checked_at"],
            "last_synced_at": "" if ad_changed else existing["last_synced_at"],
            "sync_error": "" if ad_changed else existing["sync_error"],
        })
        clause = ", ".join(f"{key} = ?" for key in values)
        db.execute(
            f"UPDATE task_boost_profiles SET {clause} WHERE id = ?",
            list(values.values()) + [existing["id"]],
        )
    else:
        values.update({
            "org_id": task["org_id"], "task_id": task_id,
            "provider": provider or "meta", "created_at": now,
        })
        db.execute(
            f"INSERT INTO task_boost_profiles ({', '.join(values)}) VALUES ({', '.join(['?'] * len(values))})",
            list(values.values()),
        )
    db.commit()
    profile = _task_boost_profile_row(db, task_id)
    integration = _performance_integration(db, task["org_id"])
    return jsonify({
        "ok": True,
        "profile": serialize_boost_profile(profile, integration),
        "performance": _task_performance_payload(db, task),
    })


def _normalize_upload_image(file):
    from PIL import Image, ImageOps

    if not file or not file.filename:
        raise ValueError("no file selected")
    original = os.path.basename(file.filename)
    ext = original.rsplit(".", 1)[1].lower() if "." in original else ""
    if ext not in PERFORMANCE_IMAGE_EXTENSIONS:
        raise ValueError("only PNG, JPEG or WebP images are allowed")
    raw = file.read()
    if not raw:
        raise ValueError("empty image file")
    if len(raw) > PERFORMANCE_MAX_IMAGE_BYTES:
        raise ValueError("image is larger than 8 MB")
    try:
        stream = io.BytesIO(raw)
        probe = Image.open(stream)
        probe.verify()
        stream.seek(0)
        image = Image.open(stream)
        image.load()
        image = ImageOps.exif_transpose(image)
    except Exception:
        raise ValueError("file is not a valid image")
    image.thumbnail((2400, 2400))
    has_alpha = image.mode in ("RGBA", "LA") or (
        image.mode == "P" and "transparency" in image.info
    )
    if has_alpha:
        image = image.convert("RGBA")
        fmt, out_ext, mime = "PNG", "png", "image/png"
    else:
        image = image.convert("RGB")
        fmt, out_ext, mime = "JPEG", "jpg", "image/jpeg"
    buffer = io.BytesIO()
    if fmt == "PNG":
        image.save(buffer, format=fmt, optimize=True)
    else:
        image.save(buffer, format=fmt, quality=90, optimize=True)
    data = buffer.getvalue()
    if len(data) > PERFORMANCE_MAX_IMAGE_BYTES:
        raise ValueError("processed image is larger than 8 MB")
    return original, data, out_ext, mime


@app.route("/api/task/<int:task_id>/performance/images", methods=["POST"])
def api_upload_performance_image(task_id):
    db = get_db()
    task = _task_performance_row(db, task_id)
    if not task:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(task["org_id"])
    if err:
        return err
    if "file" not in request.files:
        return jsonify({"error": "no file provided"}), 400
    try:
        original, data, ext, mime = _normalize_upload_image(request.files["file"])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    folder = os.path.join(
        app.config["UPLOAD_FOLDER"], "performance", str(task["org_id"]), str(task_id)
    )
    os.makedirs(folder, exist_ok=True)
    stored = (
        f"{task['org_id']}_{task_id}_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"
        f"_{secrets.token_hex(4)}.{ext}"
    )
    path = os.path.join(folder, stored)
    with open(path, "wb") as handle:
        handle.write(data)
    entry_id = request.form.get("performance_entry_id")
    if entry_id not in (None, ""):
        try:
            entry_id = int(entry_id)
        except (TypeError, ValueError):
            return jsonify({"error": "invalid performance_entry_id"}), 400
        exists = db.execute(
            "SELECT id FROM task_performance_entries WHERE id = ? AND task_id = ?",
            (entry_id, task_id),
        ).fetchone()
        if not exists:
            return jsonify({"error": "performance entry not found"}), 404
    else:
        entry_id = None
    caption = str(request.form.get("caption") or "").strip()[:240]
    include = 0 if request.form.get("include_in_report") in ("0", "false", "off") else 1
    cur = db.execute(
        """
        INSERT INTO task_performance_images
        (org_id, task_id, performance_entry_id, filename, original_filename, file_path,
         mime_type, file_size, caption, include_in_report, uploaded_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            task["org_id"], task_id, entry_id, stored, original, path, mime,
            len(data), caption, include, datetime.utcnow().isoformat(timespec="seconds"),
        ),
    )
    db.commit()
    row = db.execute(
        "SELECT * FROM task_performance_images WHERE id = ?", (cur.lastrowid,)
    ).fetchone()
    return jsonify({"ok": True, "image": serialize_image(row)})


@app.route("/api/performance-images/<int:image_id>/view", methods=["GET"])
def api_view_performance_image(image_id):
    db = get_db()
    row = db.execute(
        "SELECT * FROM task_performance_images WHERE id = ?", (image_id,)
    ).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    if not row["file_path"] or not os.path.exists(row["file_path"]):
        return jsonify({"error": "image is no longer available"}), 404
    return send_file(row["file_path"], mimetype=row["mime_type"] or None, as_attachment=False)


@app.route("/api/performance-images/<int:image_id>", methods=["POST", "DELETE"])
def api_update_performance_image(image_id):
    db = get_db()
    row = db.execute(
        "SELECT * FROM task_performance_images WHERE id = ?", (image_id,)
    ).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(row["org_id"])
    if err:
        return err
    if request.method == "DELETE":
        try:
            if row["file_path"] and os.path.exists(row["file_path"]):
                os.remove(row["file_path"])
        except OSError:
            pass
        db.execute("DELETE FROM task_performance_images WHERE id = ?", (image_id,))
        db.commit()
        return jsonify({"ok": True})
    data = request.get_json(silent=True) or {}
    caption = str(data.get("caption", row["caption"]) or "").strip()[:240]
    include = row["include_in_report"]
    if "include_in_report" in data:
        include = 1 if _truthy(data.get("include_in_report")) else 0
    db.execute(
        "UPDATE task_performance_images SET caption = ?, include_in_report = ? WHERE id = ?",
        (caption, include, image_id),
    )
    db.commit()
    saved = db.execute(
        "SELECT * FROM task_performance_images WHERE id = ?", (image_id,)
    ).fetchone()
    return jsonify({"ok": True, "image": serialize_image(saved)})


PERFORMANCE_DAILY_NUMERIC_FIELDS = (
    "spend", "impressions", "reach", "clicks", "link_clicks", "reactions",
    "comments", "shares", "saves", "video_views", "messages_started",
    "whatsapp_conversations", "leads", "conversions", "revenue", "engagements",
)


def _performance_sync_window(profile, task):
    end_date = str(profile["end_date"] or "") or date.today().isoformat()
    start_date = str(profile["start_date"] or "") or str(task["task_date"] or "")
    if not start_date:
        start_date = (date.fromisoformat(end_date) - timedelta(days=30)).isoformat()
    if start_date > end_date:
        start_date = end_date
    return start_date, end_date


def _upsert_daily_metrics(db, org_id, task_id, provider, ad_id, rows, currency, synced_at):
    if not rows:
        return 0
    columns = [
        "org_id", "task_id", "provider", "external_ad_id", "metric_date",
        "placement", "currency", "synced_at",
    ] + list(PERFORMANCE_DAILY_NUMERIC_FIELDS)
    updates = ", ".join(f"{f} = excluded.{f}" for f in PERFORMANCE_DAILY_NUMERIC_FIELDS)
    updates += ", currency = excluded.currency, synced_at = excluded.synced_at"
    sql = (
        f"INSERT INTO task_performance_daily ({', '.join(columns)}) "
        f"VALUES ({', '.join(['?'] * len(columns))}) "
        f"ON CONFLICT(task_id, provider, external_ad_id, metric_date, placement) "
        f"DO UPDATE SET {updates}"
    )
    count = 0
    for row in rows:
        metric_date = str(row.get("metric_date") or "").strip()
        if not metric_date:
            continue
        values = [
            org_id, task_id, provider, ad_id, metric_date,
            str(row.get("placement") or "").strip(), currency or "", synced_at,
        ]
        for field in PERFORMANCE_DAILY_NUMERIC_FIELDS:
            raw = row.get(field)
            values.append(float(raw or 0) if field in ("spend", "revenue") else int(raw or 0))
        db.execute(sql, values)
        count += 1
    return count


def _record_perf_sync_error(db, profile_id, integration_id, message, now):
    text = str(message or "")[:400]
    if profile_id:
        db.execute(
            "UPDATE task_boost_profiles SET sync_error = ?, updated_at = ? WHERE id = ?",
            (text, now, profile_id),
        )
    if integration_id:
        db.execute(
            "UPDATE performance_integrations SET last_error = ?, updated_at = ? WHERE id = ?",
            (text, now, integration_id),
        )
    db.commit()


def _sync_task_performance(db, task, profile, integration, include_placements=True):
    provider = str(profile["provider"] or "meta").strip().lower() or "meta"
    if provider != "meta":
        raise MetaError("Unsupported performance provider")
    if profile["tracking_ended"]:
        return {
            "ok": True, "status": str(profile["api_effective_status"] or ""),
            "rows": 0, "skipped": True, "active": False, "reason": "tracking_ended",
        }
    token = _performance_token(integration)
    if not token:
        raise MetaError("Meta integration is not connected. Add an access token in Settings.")
    ad_id = str(profile["external_ad_id"] or "").strip()
    if not ad_id:
        raise MetaError("Link a Meta ad ID to this task before syncing.")
    now = datetime.utcnow().isoformat(timespec="seconds")
    try:
        ad_status = fetch_ad_status(ad_id, token)
    except MetaError as exc:
        _record_perf_sync_error(db, profile["id"], integration["id"], str(exc), now)
        raise
    effective = str(ad_status.get("effective_status") or "").upper()
    db.execute(
        "UPDATE task_boost_profiles SET api_effective_status = ?, api_status_checked_at = ?, updated_at = ? WHERE id = ?",
        (effective, now, now, profile["id"]),
    )
    active = effective in ("ACTIVE", "PENDING_REVIEW")
    age = _age_seconds(profile["last_synced_at"])
    allow = active or age is None or age <= PERFORMANCE_POST_END_DAYS * 86400
    if not allow and profile["end_date"]:
        try:
            end_d = date.fromisoformat(str(profile["end_date"]))
            if date.today() <= end_d + timedelta(days=PERFORMANCE_POST_END_DAYS):
                allow = True
        except ValueError:
            pass
    if not allow:
        db.execute(
            "UPDATE task_boost_profiles SET sync_error = '', updated_at = ? WHERE id = ?",
            (now, profile["id"]),
        )
        db.commit()
        return {"ok": True, "status": effective, "rows": 0, "skipped": True, "active": False}
    since, until = _performance_sync_window(profile, task)
    currency = integration["currency"] or profile["currency"] or ""
    rows_synced = 0
    warning = ""
    try:
        main_rows = fetch_ad_insights(ad_id, token, since, until)
        rows_synced += _upsert_daily_metrics(
            db, task["org_id"], task["id"], provider, ad_id, main_rows, currency, now
        )
        if include_placements:
            try:
                placement_rows = fetch_placement_insights(ad_id, token, since, until)
                rows_synced += _upsert_daily_metrics(
                    db, task["org_id"], task["id"], provider, ad_id, placement_rows, currency, now
                )
            except MetaError as exc:
                warning = str(exc)
    except MetaError as exc:
        _record_perf_sync_error(db, profile["id"], integration["id"], str(exc), now)
        raise
    db.execute(
        "UPDATE task_boost_profiles SET last_synced_at = ?, sync_error = ?, updated_at = ? WHERE id = ?",
        (now, warning[:300], now, profile["id"]),
    )
    db.execute(
        "UPDATE performance_integrations SET last_sync_at = ?, last_error = ?, updated_at = ? WHERE id = ?",
        (now, warning[:300], now, integration["id"]),
    )
    db.commit()
    return {"ok": True, "status": effective, "rows": rows_synced, "warning": warning, "active": active}


def _maybe_auto_sync_task(db, task, profile, integration):
    if not _performance_sync_due(profile, integration):
        return False
    try:
        _sync_task_performance(db, task, profile, integration)
        return True
    except MetaError:
        return False


@app.route("/api/orgs/<int:org_id>/performance-integration", methods=["GET", "POST"])
def api_performance_integration(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    if request.method == "GET":
        return jsonify({"ok": True, "integration": _performance_integration_payload(db, org_id)})
    data = request.get_json(silent=True) or {}
    provider = str(data.get("provider", "meta") or "meta").strip().lower()
    if provider != "meta":
        return jsonify({"error": "only the Meta provider is supported"}), 400
    existing = _performance_integration(db, org_id, provider)
    account_id = normalize_account_id(data.get("account_id", existing["account_id"] if existing else ""))
    currency = str(data.get("currency", existing["currency"] if existing else "") or "").strip().upper()[:8]
    token_enc = existing["access_token"] if existing else ""
    token_hint = existing["token_hint"] if existing else ""
    now = datetime.utcnow().isoformat(timespec="seconds")
    if data.get("clear_token"):
        token_enc, token_hint = "", ""
    elif data.get("access_token"):
        raw_token = str(data.get("access_token")).strip()
        if raw_token and set(raw_token) != {"\u2022"} and not raw_token.startswith("\u2022"):
            token_enc = encrypt_api_key(app.config["SECRET_KEY"], raw_token)
            token_hint = mask_api_key(raw_token)
    if existing:
        db.execute(
            "UPDATE performance_integrations SET account_id = ?, currency = ?, access_token = ?, "
            "token_hint = ?, updated_at = ? WHERE id = ?",
            (account_id, currency, token_enc, token_hint, now, existing["id"]),
        )
    else:
        db.execute(
            "INSERT INTO performance_integrations (org_id, provider, account_id, currency, "
            "access_token, token_hint, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (org_id, provider, account_id, currency, token_enc, token_hint, now, now),
        )
    db.commit()
    return jsonify({"ok": True, "integration": _performance_integration_payload(db, org_id, provider)})


@app.route("/api/orgs/<int:org_id>/performance-integration/test", methods=["POST"])
def api_performance_integration_test(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    existing = _performance_integration(db, org_id)
    data = request.get_json(silent=True) or {}
    account_id = normalize_account_id(data.get("account_id", existing["account_id"] if existing else ""))
    token = str(data.get("access_token") or "").strip() or _performance_token(existing)
    if not account_id:
        return jsonify({"ok": False, "error": "Meta ad account ID is required."}), 400
    if not token:
        return jsonify({"ok": False, "error": "Meta access token is required."}), 400
    now = datetime.utcnow().isoformat(timespec="seconds")
    try:
        account = meta_test_connection(account_id, token)
    except MetaError as exc:
        if existing:
            db.execute(
                "UPDATE performance_integrations SET last_checked_at = ?, last_error = ?, updated_at = ? WHERE id = ?",
                (now, str(exc)[:400], now, existing["id"]),
            )
            db.commit()
        return jsonify({"ok": False, "error": str(exc)}), 400
    if existing:
        db.execute(
            "UPDATE performance_integrations SET account_id = ?, account_name = ?, currency = ?, "
            "last_checked_at = ?, last_error = '', updated_at = ? WHERE id = ?",
            (account_id, account.get("name") or "", account.get("currency") or "", now, now, existing["id"]),
        )
        db.commit()
    return jsonify({"ok": True, "account": account, "integration": _performance_integration_payload(db, org_id)})


@app.route("/api/task/<int:task_id>/performance/sync", methods=["POST"])
def api_task_performance_sync(task_id):
    db = get_db()
    task = _task_performance_row(db, task_id)
    if not task:
        return jsonify({"error": "not found"}), 404
    err = require_org_access(task["org_id"])
    if err:
        return err
    profile = _task_boost_profile_row(db, task_id)
    integration = _performance_integration(db, task["org_id"])
    if not profile or not (profile["external_ad_id"] or "").strip():
        return jsonify({"error": "Link a Meta ad ID to this task before syncing."}), 400
    if not integration or not _performance_token(integration):
        return jsonify({"error": "Meta integration is not connected. Add a token in Settings."}), 400
    try:
        result = _sync_task_performance(db, task, profile, integration)
    except MetaError as exc:
        return jsonify({"error": str(exc)}), 502
    return jsonify({"ok": True, "sync": result, "performance": _task_performance_payload(db, task)})


@app.route("/api/orgs/<int:org_id>/performance-integration/sync", methods=["POST"])
def api_performance_sync_all(org_id):
    err = _org_or_404(org_id)
    if err:
        return err
    db = get_db()
    integration = _performance_integration(db, org_id)
    if not integration or not _performance_token(integration):
        return jsonify({"error": "Meta integration is not connected."}), 400
    rows = db.execute(
        """
        SELECT task_id FROM task_boost_profiles
        WHERE org_id = ? AND provider = 'meta' AND COALESCE(external_ad_id, '') != ''
          AND COALESCE(tracking_ended, 0) = 0
        ORDER BY task_id
        """,
        (org_id,),
    ).fetchall()
    results = []
    for row in rows:
        task = _task_performance_row(db, row["task_id"])
        profile = _task_boost_profile_row(db, row["task_id"])
        if not task or not profile:
            continue
        try:
            outcome = _sync_task_performance(db, task, profile, integration)
            results.append({"task_id": row["task_id"], "ok": True, "sync": outcome})
        except MetaError as exc:
            results.append({"task_id": row["task_id"], "ok": False, "error": str(exc)})
    return jsonify({"ok": True, "results": results, "integration": _performance_integration_payload(db, org_id)})


def _build_task_report_context(db, org_id, task_id, with_image_data=False):
    task = _task_performance_row(db, task_id)
    if not task or int(task["org_id"]) != int(org_id):
        return None
    org = db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    if not org:
        return None
    brand_row = db.execute(
        "SELECT * FROM company_profiles WHERE org_id = ?", (org_id,)
    ).fetchone()
    brand_source = dict(brand_row) if brand_row else {}
    brand = {
        "company_name": brand_source.get("company_name") or org["name"],
        "logo_url": brand_source.get("brand_logo_url") or "",
        "primary_color": _safe_brand_color(brand_source.get("brand_primary_color"), "#162033"),
        "secondary_color": _safe_brand_color(brand_source.get("brand_secondary_color"), "#44506a"),
        "accent_color": _safe_brand_color(brand_source.get("brand_accent_color"), "#4f7cff"),
    }
    integration = _performance_integration(db, org_id)
    profile = _task_boost_profile_row(db, task_id)
    snapshot = build_performance_snapshot(
        _task_perf_entries(db, task_id), _task_perf_daily(db, task_id), profile, integration
    )
    boost = serialize_boost_profile(profile, integration)
    currency = (integration["currency"] if integration else "") or boost.get("currency") or ""
    metrics = snapshot["metrics"]
    start = boost.get("start_date") or ""
    end = boost.get("end_date") or ""
    window_label = f"{start} – {end}" if start and end else (start or end or task["task_date"] or "—")

    cards = []

    def card(label, display, key=""):
        cards.append({"label": label, "display": display, "key": key})

    card("Spend", format_money(metrics.get("spend"), currency), "spend")
    card("Impressions", format_number(metrics.get("impressions")), "impressions")
    card("Reach", format_number(metrics.get("reach")), "reach")
    card("Clicks", format_number(metrics.get("clicks")), "clicks")
    if metrics.get("link_clicks"):
        card("Link clicks", format_number(metrics.get("link_clicks")), "link_clicks")
    card("CTR", format_pct(metrics.get("ctr")), "ctr")
    if metrics.get("spend"):
        card("CPC", format_money(metrics.get("cpc"), currency), "cpc")
        card("CPM", format_money(metrics.get("cpm"), currency), "cpm")
    card("Engagements", format_number(metrics.get("engagements")), "engagements")
    card("Engagement rate", format_pct(metrics.get("engagement_rate")), "engagement_rate")
    for key, label in (
        ("reactions", "Likes / reactions"), ("comments", "Comments"),
        ("shares", "Shares"), ("saves", "Saves"), ("video_views", "Video views"),
        ("messages_started", "Messages started"),
        ("whatsapp_conversations", "WhatsApp conversations"),
        ("leads", "Leads"), ("conversions", "Conversions"),
    ):
        if metrics.get(key):
            card(label, format_number(metrics.get(key)), key)
    if metrics.get("cost_per_result") is not None:
        card("Cost per result", format_money(metrics.get("cost_per_result"), currency), "cost_per_result")
    if metrics.get("revenue"):
        card("Revenue", format_money(metrics.get("revenue"), currency), "revenue")
    if metrics.get("roas") is not None:
        card("ROAS", f"{metrics.get('roas'):,.2f}x", "roas")
    if metrics.get("frequency") is not None and metrics.get("reach"):
        card("Frequency", f"{metrics.get('frequency'):,.2f}", "frequency")

    title = task["title"] or f"{task['platform_name']} content"
    if snapshot["has_data"]:
        bits = []
        if metrics.get("spend"):
            bits.append(f"{format_money(metrics.get('spend'), currency)} spend")
        if metrics.get("impressions"):
            bits.append(f"{format_number(metrics.get('impressions'))} impressions")
        if metrics.get("reach"):
            bits.append(f"{format_number(metrics.get('reach'))} people reached")
        if metrics.get("clicks"):
            bits.append(f"{format_number(metrics.get('clicks'))} clicks ({format_pct(metrics.get('ctr'))} CTR)")
        if metrics.get("engagements"):
            bits.append(f"{format_number(metrics.get('engagements'))} engagements")
        if metrics.get("messages_started"):
            bits.append(f"{format_number(metrics.get('messages_started'))} message conversations started")
        if metrics.get("whatsapp_conversations"):
            bits.append(f"{format_number(metrics.get('whatsapp_conversations'))} WhatsApp conversations")
        if metrics.get("conversions"):
            bits.append(f"{format_number(metrics.get('conversions'))} conversions")
        elif metrics.get("leads"):
            bits.append(f"{format_number(metrics.get('leads'))} leads")
        detail = ", ".join(bits) if bits else "recorded metrics without spend or delivery values"
        source_note = (
            "Figures are API-synced from Meta Ads insights."
            if snapshot["source"] == "api"
            else "Figures are self-reported from manual performance check-ins."
        )
        summary_text = (
            f"{title} on {task['platform_name'] or 'content'} registered {detail} "
            f"for {window_label}. {source_note}"
        )
    else:
        summary_text = (
            f"No performance data has been recorded for {title} on "
            f"{task['platform_name'] or 'this platform'} yet."
        )
    timeline = snapshot["timeline"]
    increments = snapshot["increments"]
    labels = [point.get("date") or "" for point in timeline]

    def tvals(key):
        return [point.get(key) or 0 for point in timeline]

    if any(tvals("reach")) or any(tvals("impressions")):
        line_series = [
            {"name": "Reach", "color": "#5b6cf9", "values": tvals("reach")},
            {"name": "Impressions", "color": "#16a9bd", "values": tvals("impressions")},
        ]
    elif any(tvals("clicks")) or any(tvals("engagements")):
        line_series = [
            {"name": "Clicks", "color": "#5b6cf9", "values": tvals("clicks")},
            {"name": "Engagements", "color": "#19b57a", "values": tvals("engagements")},
        ]
    elif any(tvals("spend")):
        line_series = [{"name": "Spend", "color": "#e59a2f", "values": tvals("spend")}]
    else:
        line_series = []
    line_svg = svg_line_chart(labels, line_series, title="Cumulative performance")

    inc_labels = [point.get("date") or "" for point in increments]
    bar_key, bar_title = "impressions", "Daily impressions"
    if not any(point.get("impressions") for point in increments):
        if any(point.get("clicks") for point in increments):
            bar_key, bar_title = "clicks", "Daily clicks"
        elif any(point.get("engagements") for point in increments):
            bar_key, bar_title = "engagements", "Daily engagements"
        elif any(point.get("spend") for point in increments):
            bar_key, bar_title = "spend", "Daily spend"
    bar_svg = svg_bar_chart(
        inc_labels, [point.get(bar_key) or 0 for point in increments],
        color="#5b6cf9", title=bar_title,
    )
    action_items = [
        {"name": item["label"], "value": item["value"], "display": format_number(item["value"])}
        for item in snapshot["actions"] if item.get("value")
    ]
    actions_svg = svg_hbar_chart(action_items, color="#19b57a")

    placements = snapshot["placements"]
    placement_items = []
    use_spend = not any(item.get("impressions") for item in placements)
    for item in placements:
        if use_spend:
            value = item.get("spend") or 0
            display = format_money(value, currency)
        else:
            value = item.get("impressions") or 0
            display = f"{format_number(value)} impressions"
        name = " / ".join(
            part.replace("_", " ").title()
            for part in str(item.get("name") or "").split("/") if part.strip()
        ) or "Placement"
        placement_items.append({"name": name, "value": value, "display": display})
    placements_svg = svg_hbar_chart(placement_items, color="#5b6cf9")

    image_rows = _task_perf_images(db, task_id, include_only=True)
    images = []
    for row in image_rows:
        record = serialize_image(row)
        record["file_path"] = row["file_path"]
        record["view_url"] = url_for("api_view_performance_image", image_id=row["id"])
        if with_image_data:
            record["data_uri"] = image_data_uri(row["file_path"])
        images.append(record)
    source_label = {
        "api": "API synced (Meta Ads)",
        "manual": "Manual check-ins",
        "none": "No data yet",
    }.get(snapshot["source"], "No data yet")
    return {
        "org_id": org_id, "task_id": task_id,
        "org": {"id": org["id"], "name": org["name"]},
        "brand": brand,
        "task": dict(task),
        "boost": boost,
        "status": snapshot["status"],
        "snapshot": snapshot,
        "metrics": metrics,
        "kpi_cards": cards,
        "targets": snapshot["targets"],
        "observations": snapshot["observations"],
        "history": snapshot["history"],
        "actions": snapshot["actions"],
        "placements": snapshot["placements"],
        "timeline": timeline,
        "increments": increments,
        "charts": {
            "line": line_svg, "bars": bar_svg,
            "actions": actions_svg, "placements": placements_svg,
        },
        "images": images,
        "source_label": source_label,
        "currency": currency,
        "window_label": window_label,
        "summary_text": summary_text,
        "generated_at": datetime.now().strftime("%b %d, %Y %H:%M"),
        "prepared_date": date.today().isoformat(),
    }


def _report_task_or_error(db, org_id, task_id):
    if not db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone():
        return None
    task = _task_performance_row(db, task_id)
    if not task or int(task["org_id"]) != int(org_id):
        return None
    return task


def _refresh_report_task(db, org_id, task):
    profile = _task_boost_profile_row(db, task["id"])
    integration = _performance_integration(db, org_id)
    _maybe_auto_sync_task(db, task, profile, integration)


@app.route("/org/<int:org_id>/task/<int:task_id>/report")
def task_report(org_id, task_id):
    db = get_db()
    task = _report_task_or_error(db, org_id, task_id)
    if not task:
        return "Task report not found", 404
    session["org_id"] = org_id
    _refresh_report_task(db, org_id, task)
    context = _build_task_report_context(db, org_id, task_id)
    if not context:
        return "Task report not found", 404
    return render_template("task_report.html", pdf_mode=False, **context)


@app.route("/org/<int:org_id>/task/<int:task_id>/report.pdf")
def task_report_pdf(org_id, task_id):
    db = get_db()
    task = _report_task_or_error(db, org_id, task_id)
    if not task:
        return "Task report not found", 404
    session["org_id"] = org_id
    _refresh_report_task(db, org_id, task)
    context = _build_task_report_context(db, org_id, task_id, with_image_data=True)
    if not context:
        return "Task report not found", 404
    try:
        from weasyprint import HTML
    except Exception:
        return "PDF export requires WeasyPrint. Install requirements.txt to enable it.", 503
    try:
        html = render_template("task_report.html", pdf_mode=True, **context)
        pdf_bytes = HTML(string=html, base_url=BASE_DIR).write_pdf()
    except Exception as exc:  # noqa: BLE001
        app.logger.exception("PDF report export failed for task %s", task_id)
        return f"PDF export failed: {exc}", 500
    filename = f"content-report-{task_id}-{date.today().isoformat()}.pdf"
    return Response(
        pdf_bytes, mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.route("/org/<int:org_id>/task/<int:task_id>/report.xlsx")
def task_report_xlsx(org_id, task_id):
    db = get_db()
    task = _report_task_or_error(db, org_id, task_id)
    if not task:
        return "Task report not found", 404
    session["org_id"] = org_id
    _refresh_report_task(db, org_id, task)
    context = _build_task_report_context(db, org_id, task_id)
    if not context:
        return "Task report not found", 404
    try:
        stream = build_report_workbook(context)
    except Exception as exc:  # noqa: BLE001
        app.logger.exception("Excel report export failed for task %s", task_id)
        return f"Excel export failed: {exc}", 500
    filename = f"content-report-{task_id}-{date.today().isoformat()}.xlsx"
    return send_file(
        stream,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True, download_name=filename,
    )


# ---------- Application updates ----------

UPDATE_REPO = "AbelShikanda/contentcreationcalender"
UPDATE_API_BASE = "https://api.github.com"
UPDATE_CACHE_TTL = 6 * 60 * 60
APP_VERSION_FILE = os.path.join(BASE_DIR, ".app_version")
_UPDATE_CACHE = {"timestamp": 0.0, "checked_at": None, "release": None}
UPDATE_PRESERVED_NAMES = {
    ".git",
    ".env",
    ".secret_key",
    ".app_version",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".update_backups",
    "content.db",
    "content.db-wal",
    "content.db-shm",
    "uploads",
}


def _normalize_version(value):
    text = str(value or "").strip()
    if text[:1] in ("v", "V"):
        text = text[1:]
    match = re.match(r"(\d+(?:\.\d+){0,2})", text)
    if match:
        parts = match.group(1).split(".")
        while len(parts) < 3:
            parts.append("0")
        return ".".join(parts[:3])
    return text or "0.0.0"


def _version_key(value):
    normalized = _normalize_version(value)
    parts = []
    for piece in normalized.split(".")[:3]:
        match = re.match(r"\d+", piece)
        parts.append(int(match.group(0)) if match else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def _read_local_version():
    env_version = os.environ.get("CONTENT_APP_VERSION")
    if env_version:
        return _normalize_version(env_version)
    try:
        with open(APP_VERSION_FILE, "r", encoding="utf-8") as handle:
            stored = handle.read().strip()
        if stored:
            return _normalize_version(stored)
    except OSError:
        pass
    try:
        described = subprocess.check_output(
            ["git", "-C", BASE_DIR, "describe", "--tags", "--abbrev=0"],
            stderr=subprocess.DEVNULL,
            timeout=2,
            text=True,
        ).strip()
        if described:
            return _normalize_version(described)
    except Exception:
        pass
    return "0.0.0"


def _update_repo():
    return os.environ.get("CONTENT_UPDATE_REPO") or UPDATE_REPO


def _update_api_base():
    return (os.environ.get("CONTENT_UPDATE_API_BASE") or UPDATE_API_BASE).rstrip("/")


def _fetch_latest_release():
    import requests

    url = f"{_update_api_base()}/repos/{_update_repo()}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ContentCalendar-Updater",
    }
    try:
        response = requests.get(url, headers=headers, timeout=8)
    except requests.RequestException as exc:
        raise RuntimeError("Could not reach the update server.") from exc
    if response.status_code == 404:
        raise RuntimeError("No published releases were found for this repository yet.")
    if response.status_code == 403:
        raise RuntimeError("GitHub rate limit reached. Try again later.")
    if not response.ok:
        raise RuntimeError(f"Update check failed (HTTP {response.status_code}).")
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError("Update server returned an invalid response.") from exc
    tag = str(payload.get("tag_name") or payload.get("name") or "").strip()
    if not tag:
        raise RuntimeError("Latest release is missing a version tag.")
    return {
        "tag": tag,
        "version": _normalize_version(tag),
        "name": payload.get("name") or tag,
        "html_url": payload.get("html_url"),
        "body": payload.get("body") or "",
        "published_at": payload.get("published_at"),
        "prerelease": bool(payload.get("prerelease")),
        "tarball_url": payload.get("tarball_url"),
        "zipball_url": payload.get("zipball_url"),
    }


def _update_status(force=False):
    now = time.time()
    cached = _UPDATE_CACHE.get("release")
    if not force and cached and (now - float(_UPDATE_CACHE.get("timestamp") or 0)) < UPDATE_CACHE_TTL:
        release = dict(cached)
        checked_at = _UPDATE_CACHE.get("checked_at")
    else:
        release = _fetch_latest_release()
        checked_at = datetime.now().astimezone().isoformat(timespec="seconds")
        _UPDATE_CACHE["timestamp"] = now
        _UPDATE_CACHE["checked_at"] = checked_at
        _UPDATE_CACHE["release"] = dict(release)
    current_version = _read_local_version()
    latest_version = release["version"]
    return {
        "current_version": current_version,
        "latest_version": latest_version,
        "latest_tag": release.get("tag"),
        "update_available": _version_key(latest_version) > _version_key(current_version),
        "release_name": release.get("name"),
        "release_url": release.get("html_url"),
        "release_notes": release.get("body") or "",
        "published_at": release.get("published_at"),
        "checked_at": checked_at,
        "repo": _update_repo(),
    }


def _download_release_archive(download_url, destination):
    import requests

    headers = {
        "Accept": "*/*",
        "User-Agent": "ContentCalendar-Updater",
    }
    try:
        with requests.get(download_url, headers=headers, timeout=60, stream=True, allow_redirects=True) as response:
            response.raise_for_status()
            with open(destination, "wb") as handle:
                for chunk in response.iter_content(chunk_size=65536):
                    if chunk:
                        handle.write(chunk)
    except requests.RequestException as exc:
        detail = str(exc) or exc.__class__.__name__
        status = getattr(getattr(exc, "response", None), "status_code", None)
        suffix = f" (HTTP {status})" if status else ""
        raise RuntimeError(f"Could not download the release archive{suffix}: {detail}") from exc


def _extract_release_archive(archive_path, extract_dir):
    if zipfile.is_zipfile(archive_path):
        with zipfile.ZipFile(archive_path) as archive:
            root = os.path.realpath(extract_dir)
            for member in archive.infolist():
                target = os.path.realpath(os.path.join(extract_dir, member.filename))
                if target != root and not target.startswith(root + os.sep):
                    raise RuntimeError("Release archive contains an unsafe path.")
            archive.extractall(extract_dir)
        return
    with tarfile.open(archive_path, "r:*") as archive:
        try:
            archive.extractall(extract_dir, filter="data")
        except TypeError:
            archive.extractall(extract_dir)


def _backup_before_update(source_root, target):
    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    backup_root = os.path.join(target, ".update_backups", stamp)
    count = 0
    for current, dirs, files in os.walk(source_root):
        rel_dir = os.path.relpath(current, source_root)
        dirs[:] = [name for name in dirs if name not in UPDATE_PRESERVED_NAMES]
        for name in files:
            if name in UPDATE_PRESERVED_NAMES or name.startswith("content.db"):
                continue
            source_file = os.path.join(current, name)
            rel_path = name if rel_dir == "." else os.path.join(rel_dir, name)
            target_file = os.path.join(target, rel_path)
            if not os.path.isfile(target_file):
                continue
            backup_file = os.path.join(backup_root, rel_path)
            os.makedirs(os.path.dirname(backup_file), exist_ok=True)
            try:
                shutil.copy2(target_file, backup_file)
                count += 1
            except OSError:
                pass
    return backup_root if count else ""


def _apply_release_archive(archive_path, target_dir=None):
    target = os.path.abspath(target_dir or BASE_DIR)
    with tempfile.TemporaryDirectory(prefix="cc-update-") as extract_dir:
        _extract_release_archive(archive_path, extract_dir)
        entries = [os.path.join(extract_dir, name) for name in os.listdir(extract_dir)]
        directories = [entry for entry in entries if os.path.isdir(entry)]
        source_root = directories[0] if len(entries) == 1 and len(directories) == 1 else extract_dir
        backup_path = _backup_before_update(source_root, target)

        def ignore(_directory, names):
            ignored = set()
            for name in names:
                if name in UPDATE_PRESERVED_NAMES or name.startswith("content.db"):
                    ignored.add(name)
            return ignored

        shutil.copytree(
            source_root,
            target,
            dirs_exist_ok=True,
            ignore=ignore,
            copy_function=shutil.copy2,
        )
        return backup_path


@app.route("/api/updates/check")
def api_updates_check():
    force = (request.args.get("force") or "").lower() in ("1", "true", "yes")
    try:
        payload = _update_status(force=force)
    except Exception as exc:
        response = jsonify({
            "error": str(exc) or "Unable to check for updates.",
            "current_version": _read_local_version(),
        })
        response.status_code = 502
        response.headers["Cache-Control"] = "no-store"
        return response
    response = jsonify(payload)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/api/updates/apply", methods=["POST"])
def api_updates_apply():
    current_version = _read_local_version()
    try:
        release = _fetch_latest_release()
    except Exception as exc:
        return jsonify({"error": str(exc) or "Unable to check for updates."}), 502
    latest_version = release["version"]
    if not (_version_key(latest_version) > _version_key(current_version)):
        return jsonify({
            "error": "You are already running the latest version.",
            "current_version": current_version,
            "latest_version": latest_version,
            "update_available": False,
        }), 409
    download_url = release.get("tarball_url") or release.get("zipball_url")
    if not download_url:
        return jsonify({"error": "Release archive is not available for this release."}), 502
    try:
        with tempfile.TemporaryDirectory(prefix="cc-update-download-") as download_dir:
            archive_path = os.path.join(download_dir, "release-archive")
            _download_release_archive(download_url, archive_path)
            _apply_release_archive(archive_path)
        with open(APP_VERSION_FILE, "w", encoding="utf-8") as handle:
            handle.write(f"{latest_version}\n")
        _UPDATE_CACHE["timestamp"] = 0.0
        _UPDATE_CACHE["release"] = None
        _UPDATE_CACHE["checked_at"] = None
    except Exception as exc:
        return jsonify({"error": str(exc) or "Update could not be installed."}), 500
    return jsonify({
        "ok": True,
        "updated": True,
        "previous_version": current_version,
        "version": latest_version,
        "latest_version": latest_version,
        "restart_required": True,
        "message": f"Updated to v{latest_version}. Restart Content Calendar to load the new version.",
    })


_RESTART_STATE = {"pending": False}


def _restart_process():
    if os.environ.get("CONTENT_NO_SELF_RESTART", "").strip() in ("1", "true", "yes"):
        return
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    try:
        pid = os.getpid()
        script = os.path.abspath(__file__)
        helper = (
            "import os, sys, time\n"
            "pid = int(sys.argv[1])\n"
            "script = sys.argv[2]\n"
            "for _ in range(200):\n"
            "    try:\n"
            "        os.kill(pid, 0)\n"
            "    except OSError:\n"
            "        break\n"
            "    time.sleep(0.1)\n"
            "time.sleep(0.25)\n"
            "os.chdir(os.path.dirname(script))\n"
            "os.execv(sys.executable, [sys.executable, script])\n"
        )
        subprocess.Popen(
            [sys.executable, "-c", helper, str(pid), script],
            stdin=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
        )
        time.sleep(0.2)
        os._exit(0)
    except Exception:
        try:
            app.logger.exception("Self-restart failed")
        except Exception:
            pass


def _schedule_server_restart(delay=0.9):
    _RESTART_STATE["pending"] = True
    timer = threading.Timer(delay, _restart_process)
    timer.daemon = True
    timer.start()


@app.route("/api/system/restart", methods=["POST"])
def api_system_restart():
    if _RESTART_STATE["pending"]:
        return jsonify({"ok": True, "restarting": True, "already": True})
    _schedule_server_restart()
    return jsonify({
        "ok": True, "restarting": True,
        "message": "Server is restarting. Reconnecting when it is back.",
    })


@app.route("/api/health")
def api_health():
    db = get_db()
    db.execute("SELECT 1").fetchone()
    return jsonify({"ok": True, "database": True})


@app.errorhandler(HTTPException)
def handle_http_error(e):
    if request.path.startswith("/api/") or request.is_json:
        return jsonify({"error": e.description, "status": e.code}), e.code
    return e


@app.errorhandler(Exception)
def handle_unexpected_error(e):
    if isinstance(e, HTTPException):
        return handle_http_error(e)
    app.logger.exception("Unhandled error on %s %s", request.method, request.path)
    if app.debug:
        raise e
    if request.path.startswith("/api/"):
        return jsonify({"error": "internal server error"}), 500
    return "Internal server error", 500


if __name__ == "__main__":
    logging.basicConfig(
        level=os.environ.get("CONTENT_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    host = os.environ.get("CONTENT_HOST", "127.0.0.1")
    try:
        port = int(os.environ.get("CONTENT_PORT", "5050"))
    except ValueError:
        port = 5050
    debug = os.environ.get("CONTENT_DEBUG", "").lower() in ("1", "true", "yes")
    app.run(host=host, port=port, debug=debug)
