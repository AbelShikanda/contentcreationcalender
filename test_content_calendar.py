import sys
import os
import io
import json
import re
import sqlite3
import tempfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

# Run the suite against a throwaway copy of the database so tests never mutate
# the working workspace or leave generated tasks behind.
_SOURCE_DB = os.path.join(BASE_DIR, "content.db")
_TEST_DB = os.path.join(tempfile.gettempdir(), "content_calendar_pytest.db")
if os.path.exists(_SOURCE_DB):
    for _suffix in ("", "-wal", "-shm"):
        try:
            os.remove(_TEST_DB + _suffix)
        except OSError:
            pass
    _src = sqlite3.connect(_SOURCE_DB, timeout=30)
    _dst = sqlite3.connect(_TEST_DB)
    _src.backup(_dst)
    _dst.close()
    _src.close()
os.environ["CONTENT_DB_PATH"] = _TEST_DB

import app as app_module


def test_calendar_page_loads():
    """Dashboard/calendar page should return 200."""
    client = app_module.app.test_client()
    org_id = 1
    resp = client.get(f"/org/{org_id}/monthly-calendar")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}"


def test_root_redirects_to_dashboard():
    """Root should redirect to the organization dashboard."""
    client = app_module.app.test_client()
    resp = client.get("/")
    assert resp.status_code == 302
    assert "/dashboard" in resp.headers["Location"]


def test_org_switch_keeps_dashboard_as_default_destination():
    """Switching organizations should update the session used by the dashboard."""
    client = app_module.app.test_client()
    with app_module.app.app_context():
        db = app_module.get_db()
        org_ids = [r["id"] for r in db.execute("SELECT id FROM organizations ORDER BY id").fetchall()]
    assert org_ids, "test database must contain at least one organization"
    target = org_ids[-1]
    resp = client.post("/api/orgs/switch", json={"org_id": target})
    assert resp.status_code == 200
    assert resp.get_json()["org_id"] == target
    root = client.get("/")
    assert root.status_code == 302
    assert f"/org/{target}/dashboard" in root.headers["Location"]


def test_api_task_get_returns_data():
    """GET /api/task/<id> should return task details including platform fields."""
    client = app_module.app.test_client()
    # Find an existing task
    with app_module.app.app_context():
        db = app_module.get_db()
        task = db.execute("SELECT id FROM daily_tasks WHERE deleted = 0 LIMIT 1").fetchone()
    if task is None:
        # Create one against a real platform in the selected organization.
        platform_id = _first_org_platform()
        resp = client.post("/api/tasks", json={"task_date": "2026-12-25", "platform_id": platform_id})
        assert resp.status_code in (200, 409), resp.get_data(as_text=True)
        task_id = resp.get_json()["id"]
    else:
        task_id = task["id"]

    resp = client.get(f"/api/task/{task_id}")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}"
    data = resp.get_json()
    assert data["id"] == task_id
    assert "name" in data
    assert "status" in data
    assert "content" in data
    assert "link" in data
    assert "notes" in data
    assert "best_time" in data
    assert "platform_id" in data


def test_api_task_post_save_works():
    """POST /api/task/<id> should save status/content/link/notes/best_time."""
    client = app_module.app.test_client()
    # Find/create a task
    with app_module.app.app_context():
        db = app_module.get_db()
        task = db.execute("SELECT id FROM daily_tasks WHERE deleted = 0 LIMIT 1").fetchone()
    if task is None:
        platform_id = _first_org_platform()
        resp = client.post("/api/tasks", json={"task_date": "2026-12-25", "platform_id": platform_id})
        assert resp.status_code in (200, 409), resp.get_data(as_text=True)
        task_id = resp.get_json()["id"]
    else:
        task_id = task["id"]

    payload = {
        "status": "done",
        "content": "updated test content",
        "link": "https://example.com",
        "notes": "test notes",
        "best_time": "09:30",
    }
    resp = client.post(f"/api/task/{task_id}", json=payload)
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.get_data(as_text=True)}"
    data = resp.get_json()
    assert data["ok"] is True, f"Expected ok=True, got: {data}"

    # Verify it was actually saved
    resp2 = client.get(f"/api/task/{task_id}")
    saved = resp2.get_json()
    assert saved["status"] == "done", f"Expected status=done, got {saved.get('status')}"
    assert saved["content"] == "updated test content", f"Expected content='updated test content', got {saved.get('content')}"
    assert saved["link"] == "https://example.com", f"Expected link='https://example.com', got {saved.get('link')}"
    assert saved["notes"] == "test notes", f"Expected notes='test notes', got {saved.get('notes')}"
    assert saved["best_time"] == "09:30", f"Expected best_time='09:30', got {saved.get('best_time')}"


def test_api_task_delete_works():
    """DELETE /api/task/<id> should remove the task."""
    client = app_module.app.test_client()

    # Create a task on a future date
    create_resp = client.post(
        "/api/tasks",
        json={"task_date": "2026-12-25", "platform_id": 2},
    )
    assert create_resp.status_code in (200, 409), f"Create failed: {create_resp.status_code}"
    task_id = create_resp.get_json()["id"]

    # Verify it exists
    get_resp = client.get(f"/api/task/{task_id}")
    assert get_resp.status_code == 200

    # Delete it
    del_resp = client.delete(f"/api/task/{task_id}")
    assert del_resp.status_code == 200, f"Delete failed: {del_resp.status_code}"
    del_data = del_resp.get_json()
    assert del_data["ok"] is True

    # Verify it's gone
    get_resp2 = client.get(f"/api/task/{task_id}")
    assert get_resp2.status_code == 404


def test_api_create_and_delete_full_cycle():
    """Full cycle: create task, verify exists, delete it, verify gone."""
    client = app_module.app.test_client()

    # Create a new task on a far-future date
    create_resp = client.post(
        "/api/tasks",
        json={"task_date": "2026-12-31", "platform_id": 3},
    )
    if create_resp.status_code == 409:
        task_id = create_resp.get_json()["id"]
    else:
        assert create_resp.status_code == 200
        task_id = create_resp.get_json()["id"]

    # Verify it exists
    get_resp = client.get(f"/api/task/{task_id}")
    assert get_resp.status_code == 200

    # Delete it
    del_resp = client.delete(f"/api/task/{task_id}")
    assert del_resp.status_code == 200
    assert del_resp.get_json()["ok"] is True

    # Verify it's gone
    get_resp2 = client.get(f"/api/task/{task_id}")
    assert get_resp2.status_code == 404


def test_delete_nonexistent_task_returns_404():
    """DELETE /api/task/<id> for non-existent task returns 404."""
    client = app_module.app.test_client()
    resp = client.delete("/api/task/999999")
    assert resp.status_code == 404


def test_save_nonexistent_task_returns_404():
    """POST /api/task/<id> for non-existent task returns 404."""
    client = app_module.app.test_client()
    resp = client.post("/api/task/999999", json={"status": "done"})
    assert resp.status_code == 404


def test_health_endpoint():
    """Health endpoint should confirm the database is reachable."""
    client = app_module.app.test_client()
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ok"] is True and data["database"] is True


def test_monthly_calendar_renders_weekday_headers():
    """Calendar grid must render Monday-Sunday column headers."""
    client = app_module.app.test_client()
    resp = client.get("/org/1/monthly-calendar")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    for day in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"):
        assert f">{day}<" in body, f"Missing weekday header: {day}"


def test_invalid_task_date_returns_400():
    """Creating a task with a malformed date should fail gracefully, not 500."""
    client = app_module.app.test_client()
    resp = client.post("/api/tasks", json={"task_date": "not-a-date", "platform_id": 1})
    assert resp.status_code == 400
    assert "error" in resp.get_json()


def test_invalid_generate_week_start_returns_400():
    """Generating a week with a bad start date should return 400."""
    client = app_module.app.test_client()
    resp = client.post("/api/generate-week", json={"start": "2026-13-45"})
    assert resp.status_code == 400


def test_best_time_must_be_unique_per_day():
    """Two tasks on the same day cannot use the same best_time."""
    client = app_module.app.test_client()
    day = "2098-07-04"
    ids = []
    for platform_id in (2, 3):
        resp = client.post("/api/tasks", json={"task_date": day, "platform_id": platform_id})
        assert resp.status_code in (200, 409), resp.get_data(as_text=True)
        ids.append(resp.get_json()["id"])

    assert client.post(f"/api/task/{ids[0]}", json={"best_time": "13:00"}).status_code == 200
    conflict = client.post(f"/api/task/{ids[1]}", json={"best_time": "13:00"})
    assert conflict.status_code == 409
    assert "already used" in conflict.get_json()["error"]

    invalid = client.post(f"/api/task/{ids[1]}", json={"best_time": "25:99"})
    assert invalid.status_code == 400

    assert client.post(f"/api/task/{ids[1]}", json={"best_time": "14:00"}).status_code == 200
    for task_id in ids:
        client.delete(f"/api/task/{task_id}")


def test_social_profile_update():
    """PUT /api/social-profiles/<id> updates platform and URL."""
    client = app_module.app.test_client()
    with app_module.app.app_context():
        db = app_module.get_db()
        org_id = db.execute("SELECT id FROM organizations ORDER BY id LIMIT 1").fetchone()["id"]

    created = client.post(
        f"/api/orgs/{org_id}/social-profiles",
        json={"platform": "TestNet", "url": "https://example.com/test"},
    )
    assert created.status_code == 200, created.get_data(as_text=True)

    with app_module.app.app_context():
        db = app_module.get_db()
        row = db.execute(
            "SELECT id FROM company_social_profiles WHERE org_id = ? AND platform = 'TestNet' ORDER BY id DESC LIMIT 1",
            (org_id,),
        ).fetchone()
    assert row is not None

    updated = client.put(
        f"/api/social-profiles/{row['id']}",
        json={"platform": "TestNet2", "url": "https://example.com/test2"},
    )
    assert updated.status_code == 200, updated.get_data(as_text=True)
    assert updated.get_json()["ok"] is True

    with app_module.app.app_context():
        db = app_module.get_db()
        saved = db.execute(
            "SELECT platform, url FROM company_social_profiles WHERE id = ?", (row["id"],)
        ).fetchone()
    assert saved["platform"] == "TestNet2"
    assert saved["url"] == "https://example.com/test2"

    assert client.delete(f"/api/social-profiles/{row['id']}").status_code == 200


def test_metrics_page_includes_breakdowns():
    """Metrics page exposes operational, platform and insight sections."""
    client = app_module.app.test_client()
    resp = client.get("/org/1/metrics")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    for text in (
        "Content performance",
        "Platform performance",
        "Content pillar performance",
        "Publishing consistency",
        "Performance insights",
        "Measured platform analytics are not connected",
    ):
        assert text in body, f"Missing metrics section: {text}"


def test_metrics_filters_and_export_respect_query():
    """Metrics filters should render as active and CSV export should carry them."""
    client = app_module.app.test_client()
    resp = client.get("/org/1/metrics?range=7&platform=3")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Last 7 days" in body
    assert "Platform: LinkedIn" in body

    export = client.get("/org/1/metrics/export.csv?range=7&platform=3")
    assert export.status_code == 200
    assert "text/csv" in export.headers["Content-Type"]
    assert "attachment; filename=" in export.headers["Content-Disposition"]
    csv_body = export.get_data(as_text=True)
    assert "Metrics export" in csv_body
    assert "LinkedIn" in csv_body
    assert "Reach" in csv_body


def test_knowledge_page_includes_hub_workspace():
    """Knowledge Hub exposes library, categories, upload and drawers."""
    client = app_module.app.test_client()
    resp = client.get("/org/1/knowledge")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    for text in (
        "Knowledge Hub",
        "All knowledge",
        "Organization Profile",
        "Content Strategy",
        "Market Research",
        "Upload documents",
        'id="knowledge-grid"',
        'id="knowledge-upload-drawer"',
        'id="knowledge-doc-drawer"',
        "knowledge.js",
    ):
        assert text in body, f"Missing knowledge element: {text}"


def test_knowledge_document_metadata_search_download_and_delete():
    """Document upload metadata, search, download and cleanup use real records."""
    client = app_module.app.test_client()
    token = "uniqueknowledgecdptoken"
    resp = client.post(
        "/api/orgs/1/documents",
        data={
            "file": (io.BytesIO(("Knowledge upload body " + token).encode("utf-8")), "knowledge_test.txt"),
            "title": "Knowledge Test Document",
            "description": "Temporary document for the regression suite.",
            "category": "Market Research",
            "tags": "alpha,beta",
            "source_name": "Regression source",
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    payload = resp.get_json()
    doc_id = payload["id"]
    try:
        assert payload["document"]["title"] == "Knowledge Test Document"
        assert payload["document"]["category"] == "Market Research"
        assert payload["document"]["extraction_status"] == "done"

        updated = client.post(
            f"/api/documents/{doc_id}",
            json={"description": "Updated metadata", "tags": "gamma", "source_url": "https://example.com/source"},
        )
        assert updated.status_code == 200
        assert updated.get_json()["document"]["description"] == "Updated metadata"

        search = client.get(f"/api/orgs/1/documents/search?q={token}")
        assert search.status_code == 200
        results = search.get_json()["documents"]
        assert any(row["id"] == doc_id for row in results)
        assert any(token in (row.get("match_snippet") or "") for row in results)

        download = client.get(f"/api/documents/{doc_id}/download")
        assert download.status_code == 200
        assert token.encode("utf-8") in download.data
    finally:
        client.delete(f"/api/documents/{doc_id}")


def test_profile_partial_update_preserves_existing_fields():
    """Partial profile saves from Settings should not clear unrelated knowledge."""
    client = app_module.app.test_client()
    before = client.get("/api/orgs/1/profile").get_json().get("profile") or {}
    original_email = before.get("contact_email", "")
    original_industry = before.get("industry", "")
    saved = client.post("/api/orgs/1/profile", json={"contact_email": "qa@example.com"})
    assert saved.status_code == 200
    after = client.get("/api/orgs/1/profile").get_json()["profile"]
    assert after["contact_email"] == "qa@example.com"
    assert (after["industry"] or "") == original_industry
    client.post("/api/orgs/1/profile", json={"contact_email": original_email})


def test_organization_export_preserves_org_scope():
    """Settings export should return only the selected organization's data."""
    client = app_module.app.test_client()
    resp = client.get("/api/orgs/1/export")
    assert resp.status_code == 200
    assert "application/json" in resp.headers["Content-Type"]
    payload = resp.get_json()
    assert payload["organization"]["id"] == 1
    assert all(row["org_id"] == 1 for row in payload["tasks"])
    assert all(row["org_id"] == 1 for row in payload["platforms"])


def test_dashboard_page_loads():
    """Dashboard should render the operational command center sections."""
    client = app_module.app.test_client()
    resp = client.get("/org/1/dashboard")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    for text in (
        "Content activity",
        "Upcoming schedule",
        "Tasks &amp; attention",
        "Recent activity",
        "Latest intelligence",
        "Recent ideas",
        "Quick actions",
    ):
        assert text in body, f"Missing dashboard section: {text}"


def test_agenda_page_loads():
    """Agenda should render the next 30 days view."""
    client = app_module.app.test_client()
    resp = client.get("/org/1/agenda")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Agenda" in body
    assert "Month" in body and "Week" in body


def test_day_view_loads():
    """Day view should render a single selected date."""
    client = app_module.app.test_client()
    resp = client.get("/org/1/day?date=2026-12-25")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "2026" in body
    assert "Month" in body and "Agenda" in body


def test_move_task_between_dates_and_conflicts():
    """POST task_date moves a task; platform and time conflicts return 409."""
    client = app_module.app.test_client()
    with app_module.app.app_context():
        db = app_module.get_db()
        db.execute("DELETE FROM daily_tasks WHERE task_date IN ('2098-09-01','2098-09-02','2098-09-03')")
        db.commit()

    def create(day, platform_id):
        resp = client.post("/api/tasks", json={"task_date": day, "platform_id": platform_id})
        assert resp.status_code in (200, 409), resp.get_data(as_text=True)
        return resp.get_json()["id"]

    first = create("2098-09-01", 2)
    moved = client.post(f"/api/task/{first}", json={"task_date": "2098-09-02"})
    assert moved.status_code == 200, moved.get_data(as_text=True)
    detail = client.get(f"/api/task/{first}").get_json()
    assert detail["task_date"] == "2098-09-02"

    second = create("2098-09-01", 2)
    clash = client.post(f"/api/task/{first}", json={"task_date": "2098-09-01"})
    assert clash.status_code == 409
    assert clash.get_json()["conflict"] == "platform"

    assert client.post(f"/api/task/{first}", json={"best_time": "09:00"}).status_code == 200
    third = create("2098-09-03", 3)
    assert client.post(f"/api/task/{third}", json={"best_time": "09:00"}).status_code == 200
    time_clash = client.post(f"/api/task/{first}", json={"task_date": "2098-09-03"})
    assert time_clash.status_code == 409
    assert "already used" in time_clash.get_json()["error"]

    with app_module.app.app_context():
        db = app_module.get_db()
        db.execute("DELETE FROM daily_tasks WHERE task_date IN ('2098-09-01','2098-09-02','2098-09-03')")
        db.commit()


def test_task_title_and_platform_change():
    """Tasks should save titles and support validated platform changes."""
    client = app_module.app.test_client()
    day = "2098-10-01"
    with app_module.app.app_context():
        db = app_module.get_db()
        db.execute("DELETE FROM daily_tasks WHERE task_date = ?", (day,))
        db.commit()

    created = client.post("/api/tasks", json={"task_date": day, "platform_id": 2})
    assert created.status_code == 200, created.get_data(as_text=True)
    task_id = created.get_json()["id"]

    saved = client.post(f"/api/task/{task_id}", json={"title": "Premium working title", "content": "Draft body"})
    assert saved.status_code == 200, saved.get_data(as_text=True)
    detail = client.get(f"/api/task/{task_id}").get_json()
    assert detail["title"] == "Premium working title"
    assert detail["platform_id"] == 2

    moved = client.post(f"/api/task/{task_id}", json={"platform_id": 3})
    assert moved.status_code == 200, moved.get_data(as_text=True)
    detail = client.get(f"/api/task/{task_id}").get_json()
    assert detail["platform_id"] == 3
    assert detail["name"] == "LinkedIn"

    clash_task = client.post("/api/tasks", json={"task_date": day, "platform_id": 2})
    assert clash_task.status_code == 200, clash_task.get_data(as_text=True)
    clash = client.post(f"/api/task/{task_id}", json={"platform_id": 2})
    assert clash.status_code == 409
    assert clash.get_json()["conflict"] == "platform"

    invalid = client.post(f"/api/task/{task_id}", json={"platform_id": 999999})
    assert invalid.status_code == 400

    with app_module.app.app_context():
        db = app_module.get_db()
        db.execute("DELETE FROM daily_tasks WHERE task_date = ?", (day,))
        db.commit()


def test_manual_revision_roundtrip():
    """Manual revisions should snapshot the current task content."""
    client = app_module.app.test_client()
    day = "2098-10-02"
    with app_module.app.app_context():
        db = app_module.get_db()
        db.execute("DELETE FROM daily_tasks WHERE task_date = ?", (day,))
        db.commit()

    created = client.post("/api/tasks", json={"task_date": day, "platform_id": 2})
    task_id = created.get_json()["id"]
    client.post(f"/api/task/{task_id}", json={"title": "Snapshot title", "content": "Snapshot body", "notes": "Snapshot notes"})
    revision = client.post(f"/api/task/{task_id}/revisions", json={"description": "Before edits"})
    assert revision.status_code == 200, revision.get_data(as_text=True)
    assert revision.get_json()["version"] == 1

    history = client.get(f"/api/task/{task_id}/generation-history").get_json()["history"]
    assert len(history) == 1
    row = history[0]
    ctx = app_module.json.loads(row["context_snapshot"])
    content = app_module.json.loads(row["generated_content"])
    assert ctx["manual_revision"] is True
    assert ctx["description"] == "Before edits"
    assert content["title"] == "Snapshot title"
    assert content["main_content"] == "Snapshot body"
    assert content["notes"] == "Snapshot notes"

    with app_module.app.app_context():
        db = app_module.get_db()
        db.execute("DELETE FROM content_generation_history WHERE task_id = ?", (task_id,))
        db.execute("DELETE FROM daily_tasks WHERE task_date = ?", (day,))
        db.commit()


def test_calendar_contains_premium_editor_drawer():
    """Monthly calendar should render the editor drawer workspace."""
    client = app_module.app.test_client()
    resp = client.get("/org/1/monthly-calendar")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    for text in (
        "editor-drawer-panel", "Content information", "AI content generation",
        "Publishing status", "Scheduling", "Revision history",
        "drawer-platform-select", "drawer-time", "drawer-title-input",
        'data-picker-target="drawer-date-input"', 'data-picker-target="drawer-time"',
    ):
        assert text in body, f"Missing editor drawer element: {text}"


def test_settings_page_loads():
    """Settings page should expose supported configuration sections."""
    client = app_module.app.test_client()
    resp = client.get("/org/1/settings")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    for text in (
        "Settings",
        "Organization profile",
        "Brand identity",
        "Content strategy",
        "Integrations",
        "AI configuration",
        "Scheduling preferences",
        "Security &amp; data",
        "Activity",
        'id="settings-savebar"',
        "settings.js",
    ):
        assert text in body, f"Missing settings section: {text}"


def test_generation_settings_roundtrip():
    """Generation settings should save and read back."""
    client = app_module.app.test_client()
    before = client.get("/api/orgs/1/generation-settings").get_json()["settings"]
    old_max = before.get("max_generations_per_day", 10)
    saved = client.post(
        "/api/orgs/1/generation-settings",
        json={"max_generations_per_day": 12, "generation_preference": "creative"},
    )
    assert saved.status_code == 200, saved.get_data(as_text=True)
    after = client.get("/api/orgs/1/generation-settings").get_json()["settings"]
    assert after["max_generations_per_day"] == 12
    assert after["generation_preference"] == "creative"
    client.post(
        "/api/orgs/1/generation-settings",
        json={"max_generations_per_day": old_max, "generation_preference": before.get("generation_preference", "balanced")},
    )


def test_scheduler_api_and_unscheduled_roundtrip():
    """Scheduler API should move real tasks between backlog and dated weeks."""
    client = app_module.app.test_client()
    day = "2098-11-03"
    end = "2098-11-09"

    def cleanup(task_id=None):
        with app_module.app.app_context():
            db = app_module.get_db()
            if task_id:
                db.execute("DELETE FROM daily_tasks WHERE id = ?", (task_id,))
            db.execute(
                "DELETE FROM daily_tasks WHERE task_date BETWEEN ? AND ?",
                (day, end),
            )
            db.commit()

    cleanup()
    task_id = None
    try:
        created = client.post(
            "/api/tasks",
            json={"platform_id": 2, "title": "Scheduler backlog test", "content": "Backlog body"},
        )
        assert created.status_code == 200, created.get_data(as_text=True)
        task_id = created.get_json()["id"]

        detail = client.get(f"/api/task/{task_id}").get_json()
        assert detail["task_date"] is None

        payload = client.get(f"/api/scheduler?start={day}&end={end}").get_json()
        assert payload["start"] == day
        assert payload["end"] == end
        assert len(payload["weeks"]) == 1
        assert len(payload["weeks"][0]["days"]) == 7
        assert task_id in [task["id"] for task in payload["unscheduled"]]
        assert payload["unscheduled_count"] >= 1

        scheduled = client.post(f"/api/task/{task_id}", json={"task_date": day})
        assert scheduled.status_code == 200, scheduled.get_data(as_text=True)
        assert client.get(f"/api/task/{task_id}").get_json()["task_date"] == day

        payload = client.get(f"/api/scheduler?start={day}&end={end}").get_json()
        day_tasks = payload["weeks"][0]["days"][0]["tasks"]
        assert task_id in [task["id"] for task in day_tasks]
        assert task_id not in [task["id"] for task in payload["unscheduled"]]

        unscheduled = client.post(f"/api/task/{task_id}", json={"task_date": None})
        assert unscheduled.status_code == 200, unscheduled.get_data(as_text=True)
        assert client.get(f"/api/task/{task_id}").get_json()["task_date"] is None

        payload = client.get(f"/api/scheduler?start={day}&end={end}").get_json()
        assert task_id in [task["id"] for task in payload["unscheduled"]]
    finally:
        cleanup(task_id)


def test_unscheduled_task_validates_best_time():
    """Unscheduled tasks must still reject malformed best_time values."""
    client = app_module.app.test_client()
    task_id = None
    try:
        created = client.post(
            "/api/tasks",
            json={"platform_id": 2, "title": "Unscheduled time validation"},
        )
        assert created.status_code == 200, created.get_data(as_text=True)
        task_id = created.get_json()["id"]

        invalid = client.post(f"/api/task/{task_id}", json={"best_time": "25:99"})
        assert invalid.status_code == 400

        valid = client.post(f"/api/task/{task_id}", json={"best_time": "08:15"})
        assert valid.status_code == 200, valid.get_data(as_text=True)
        assert client.get(f"/api/task/{task_id}").get_json()["best_time"] == "08:15"
    finally:
        if task_id:
            client.delete(f"/api/task/{task_id}")


def test_scheduler_page_loads_weekly_board():
    """Scheduler should render the weekly board and shared task drawer."""
    client = app_module.app.test_client()
    start = "2098-11-10"
    end = "2098-11-16"

    def cleanup():
        with app_module.app.app_context():
            db = app_module.get_db()
            db.execute(
                "DELETE FROM daily_tasks WHERE task_date BETWEEN ? AND ?",
                (start, end),
            )
            db.commit()

    cleanup()
    try:
        resp = client.get(f"/org/1/scheduler?start={start}&end={end}")
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        for text in (
            "Weekly scheduling board",
            "Unscheduled",
            'id="scheduler-app"',
            'id="scheduler-board"',
            "task_drawer.js",
            "Content information",
        ):
            assert text in body, f"Missing scheduler element: {text}"
    finally:
        cleanup()


if __name__ == "__main__":
    tests = [
        test_calendar_page_loads,
        test_root_redirects_to_calendar,
        test_api_task_get_returns_data,
        test_api_task_post_save_works,
        test_api_task_delete_works,
        test_api_create_and_delete_full_cycle,
        test_delete_nonexistent_task_returns_404,
        test_save_nonexistent_task_returns_404,
        test_health_endpoint,
        test_monthly_calendar_renders_weekday_headers,
        test_invalid_task_date_returns_400,
        test_invalid_generate_week_start_returns_400,
        test_best_time_must_be_unique_per_day,
        test_social_profile_update,
        test_metrics_page_includes_breakdowns,
        test_knowledge_page_includes_full_crud_tabs,
        test_dashboard_page_loads,
        test_agenda_page_loads,
        test_day_view_loads,
        test_move_task_between_dates_and_conflicts,
        test_task_title_and_platform_change,
        test_manual_revision_roundtrip,
        test_calendar_contains_premium_editor_drawer,
        test_settings_page_loads,
        test_generation_settings_roundtrip,
        test_scheduler_api_and_unscheduled_roundtrip,
        test_unscheduled_task_validates_best_time,
        test_scheduler_page_loads_weekly_board,
    ]

    passed = 0
    failed = 0
    for t in tests:
        try:
            t()
            print(f"PASS: {t.__name__}")
            passed += 1
        except Exception as e:
            print(f"FAIL: {t.__name__} — {e}")
            failed += 1

    print(f"\n{passed} passed, {failed} failed out of {len(tests)} tests.")
    if failed:
        sys.exit(1)


def _first_org_platform():
    with app_module.app.app_context():
        db = app_module.get_db()
        row = db.execute(
            "SELECT id FROM platforms WHERE org_id = 1 AND active = 1 ORDER BY id LIMIT 1"
        ).fetchone()
        return row["id"] if row else None


def _free_future_task_slot(platform_id, start="2032-01-15"):
    from datetime import date, timedelta
    with app_module.app.app_context():
        db = app_module.get_db()
        day = date.fromisoformat(start)
        for _ in range(370):
            iso = day.isoformat()
            exists = db.execute(
                "SELECT id FROM daily_tasks WHERE org_id = 1 AND platform_id = ? AND task_date = ?",
                (platform_id, iso),
            ).fetchone()
            if not exists:
                return iso
            day += timedelta(days=1)
    return start


def test_ideas_workspace_pages_render():
    """Ideas and Intelligence should render their premium workspace shells."""
    client = app_module.app.test_client()
    ideas_resp = client.get("/org/1/ideas")
    assert ideas_resp.status_code == 200
    ideas_html = ideas_resp.get_data(as_text=True)
    assert "Ideas &amp; inspiration" in ideas_html
    assert 'id="ideas-board"' in ideas_html
    assert "ideas.js" in ideas_html
    assert 'id="ideas-data"' in ideas_html

    intel_resp = client.get("/org/1/intelligence")
    assert intel_resp.status_code == 200
    intel_html = intel_resp.get_data(as_text=True)
    assert "Market intelligence" in intel_html
    assert 'id="intel-feed"' in intel_html
    assert "intelligence.js" in intel_html
    assert 'id="intel-data"' in intel_html


def test_ideas_api_crud_filters_and_content_handoff():
    """Create, filter, approve, schedule, and clean up an idea."""
    client = app_module.app.test_client()
    platform_id = _first_org_platform()
    assert platform_id is not None
    task_date = _free_future_task_slot(platform_id)
    title = "Test workspace idea 2032"
    idea_id = None
    task_id = None
    try:
        resp = client.post("/api/ideas", json={
            "title": title,
            "description": "A test idea created by the regression suite.",
            "pillar": "Testing",
            "priority": "high",
            "platform_id": platform_id,
        })
        assert resp.status_code == 200, resp.get_data(as_text=True)
        idea = resp.get_json()["idea"]
        idea_id = idea["id"]
        assert idea["title"] == title
        assert idea["priority"] == "high"

        filtered = client.get("/api/ideas", query_string={"q": title})
        assert filtered.status_code == 200
        matches = filtered.get_json()["ideas"]
        assert any(item["id"] == idea_id for item in matches)

        updated = client.post(f"/api/ideas/{idea_id}", json={
            "status": "approved",
            "content_angle": "Lead with the lesson, then show the proof.",
            "review_notes": "Approved in test.",
        })
        assert updated.status_code == 200
        assert updated.get_json()["idea"]["status"] == "approved"
        assert updated.get_json()["idea"]["approved_at"]

        handoff = client.post(f"/api/ideas/{idea_id}/create-content", json={
            "platform_id": platform_id,
            "task_date": task_date,
            "best_time": "09:45",
        })
        assert handoff.status_code == 200, handoff.get_data(as_text=True)
        task_id = handoff.get_json()["task_id"]
        assert handoff.get_json()["idea"]["status"] == "scheduled"

        with app_module.app.app_context():
            db = app_module.get_db()
            task = db.execute(
                "SELECT title, idea_id, task_date, platform_id FROM daily_tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
        assert task is not None
        assert task["title"] == title
        assert task["idea_id"] == idea_id
        assert task["task_date"] == task_date
        assert task["platform_id"] == platform_id
    finally:
        with app_module.app.app_context():
            db = app_module.get_db()
            if task_id:
                db.execute("DELETE FROM daily_tasks WHERE id = ?", (task_id,))
            if idea_id:
                db.execute("DELETE FROM content_idea_usage WHERE idea_id = ?", (idea_id,))
                db.execute("DELETE FROM content_ideas WHERE id = ?", (idea_id,))
            db.commit()


def test_intelligence_actions_and_idea_conversion_are_idempotent():
    """Signal actions update state and match-to-idea conversion is deduplicated."""
    client = app_module.app.test_client()
    with app_module.app.app_context():
        db = app_module.get_db()
        match = db.execute(
            """
            SELECT id, org_id, saved_at, dismissed_at, reviewed_at, review_status,
                   content_opportunity, content_idea_id
            FROM organization_activity_matches
            WHERE org_id = 1 AND content_idea_id IS NULL
            ORDER BY id DESC LIMIT 1
            """
        ).fetchone()
    if match is None:
        return
    match_id = match["id"]
    original = dict(match)
    idea_id = None
    try:
        saved = client.post(f"/api/matches/{match_id}/action", json={"action": "save"})
        assert saved.status_code == 200
        assert saved.get_json()["saved_at"]

        reviewed = client.post(f"/api/matches/{match_id}/action", json={"action": "mark_reviewed"})
        assert reviewed.status_code == 200
        assert reviewed.get_json()["review_status"] in ("reviewed", "accepted")

        dismissed = client.post(f"/api/matches/{match_id}/action", json={"action": "dismiss"})
        assert dismissed.status_code == 200
        assert dismissed.get_json()["dismissed_at"]
        assert dismissed.get_json()["review_status"] == "dismissed"

        restored = client.post(f"/api/matches/{match_id}/action", json={"action": "restore"})
        assert restored.status_code == 200
        assert restored.get_json()["dismissed_at"] == ""

        first = client.post(f"/api/matches/{match_id}/create-idea", json={
            "title": "Test intelligence conversion idea",
            "pillar": "Intelligence",
            "priority": "high",
        })
        assert first.status_code == 200, first.get_data(as_text=True)
        idea_id = first.get_json()["idea_id"]
        assert first.get_json()["idea"]["intelligence_match_id"] == match_id

        second = client.post(f"/api/matches/{match_id}/create-idea", json={})
        assert second.status_code == 200
        assert second.get_json()["already"] is True
        assert second.get_json()["idea_id"] == idea_id
    finally:
        with app_module.app.app_context():
            db = app_module.get_db()
            if idea_id:
                db.execute("DELETE FROM content_idea_usage WHERE idea_id = ?", (idea_id,))
                db.execute("DELETE FROM content_ideas WHERE id = ?", (idea_id,))
            db.execute(
                """
                UPDATE organization_activity_matches
                SET saved_at = ?, dismissed_at = ?, reviewed_at = ?, review_status = ?,
                    content_opportunity = ?, content_idea_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    original["saved_at"] or "", original["dismissed_at"] or "",
                    original["reviewed_at"] or "", original["review_status"],
                    original["content_opportunity"], original["content_idea_id"],
                    app_module.datetime.utcnow().isoformat(), match_id,
                ),
            )
            db.commit()


# ---------------------------------------------------------------------------
# Regression tests for the calendar progress + platform operations upgrade
# ---------------------------------------------------------------------------

def test_platform_workspace_reports_operational_counts():
    """Platform KPIs and cards must match real database records."""
    client = app_module.app.test_client()
    with app_module.app.app_context():
        db = app_module.get_db()
        org_id = 1
        rows = db.execute(
            "SELECT id, active, tier FROM platforms WHERE org_id = ? ORDER BY id", (org_id,)
        ).fetchall()
        total = len(rows)
        active = sum(1 for r in rows if r["active"])
        paused = total - active
        tier1 = sum(1 for r in rows if (r["tier"] or "").lower().startswith("tier 1"))
        today = app_module.date.today()
        horizon = (today + app_module.timedelta(days=30)).isoformat()
        scheduled_30 = db.execute(
            "SELECT COUNT(*) AS c FROM daily_tasks "
            "WHERE org_id = ? AND deleted = 0 AND task_date BETWEEN ? AND ?",
            (org_id, today.isoformat(), horizon),
        ).fetchone()["c"]

    resp = client.get(f"/org/{org_id}/platforms")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)

    def kpi(key):
        match = re.search(r'data-platform-kpi="%s">(\d+)<' % key, body)
        assert match, f"missing KPI {key}"
        return int(match.group(1))

    assert kpi("total") == total
    assert kpi("active") == active
    assert kpi("paused") == paused
    assert kpi("tier1") == tier1
    assert kpi("scheduled30") == scheduled_30

    # Duplicate platform names must stay distinct by id.
    for row in rows:
        assert f'data-platform-id="{row["id"]}"' in body, f"platform {row['id']} missing"
    assert len(re.findall(r'class="platform-card(?:\s|")', body)) == total
    assert body.count("data-platform-manage") == total
    assert "data-platform-delete" not in body
    assert "Add platform" not in body


def test_monthly_calendar_progress_payload_is_consistent():
    """Day and month progress must agree with the rendered task payload."""
    client = app_module.app.test_client()
    resp = client.get("/org/1/monthly-calendar")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)

    match = re.search(r'id="calendar-days-data">(.*?)</script>', body, re.S)
    assert match, "calendar day payload missing"
    days = json.loads(match.group(1))
    assert days, "calendar should expose day data"

    for day in days:
        assert 0 <= day["pct"] <= 100
        assert day["total"] == len(day["tasks"])
        done = sum(1 for t in day["tasks"] if t["status"] == "done")
        assert day["done"] == done
        expected = int((done / day["total"]) * 100) if day["total"] else 0
        assert day["pct"] == expected

    total = sum(d["total"] for d in days)
    done = sum(d["done"] for d in days)
    month_pct = int((done / total) * 100) if total else 0

    kpi_total = re.search(r'data-kpi="total">(\d+)<', body)
    kpi_done = re.search(r'data-kpi="done">(\d+)<', body)
    month = re.search(r'data-month-pct>(\d+)%<', body)
    assert kpi_total and int(kpi_total.group(1)) == total
    assert kpi_done and int(kpi_done.group(1)) == done
    assert month and int(month.group(1)) == month_pct

    for marker in ('class="cal-more"', "cal-quick-add", 'id="day-drawer"', "calendar.js"):
        assert marker in body, f"missing calendar element: {marker}"


def test_week_day_and_agenda_views_render_progress():
    """Every calendar view must expose progress and the shared task drawer."""
    client = app_module.app.test_client()

    # Generation is explicit now; create the next 7 days for this org.
    generated = client.post(
        "/api/generate-week", json={"start": app_module.date.today().isoformat()}
    )
    assert generated.status_code == 200, generated.get_data(as_text=True)

    day_resp = client.get("/org/1/day")
    assert day_resp.status_code == 200
    day_body = day_resp.get_data(as_text=True)
    assert "day-timeline-row" in day_body or "ws-empty-state" in day_body
    assert "task-drawer" in day_body
    assert "progressbar" in day_body

    week = client.get("/org/1/calendar")
    assert week.status_code == 200
    week_body = week.get_data(as_text=True)
    assert "week-cal-grid" in week_body
    assert "cal-ring" in week_body
    assert "task-drawer" in week_body

    agenda = client.get("/org/1/agenda")
    assert agenda.status_code == 200
    agenda_body = agenda.get_data(as_text=True)
    assert "agenda-groups" in agenda_body
    assert "task-drawer" in agenda_body
    if "agenda-group" in agenda_body:
        assert "cal-ring" in agenda_body


def test_calendar_views_do_not_autogenerate_tasks():
    """Loading calendar pages must not silently create tasks."""
    client = app_module.app.test_client()
    with app_module.app.app_context():
        db = app_module.get_db()
        before = db.execute("SELECT COUNT(*) AS c FROM daily_tasks WHERE org_id = 1").fetchone()["c"]

    for path in (
        "/org/1/dashboard",
        "/org/1/monthly-calendar",
        "/org/1/calendar",
        "/org/1/day",
        "/org/1/scheduler",
    ):
        resp = client.get(path)
        assert resp.status_code == 200, f"{path} returned {resp.status_code}"

    with app_module.app.app_context():
        db = app_module.get_db()
        after = db.execute("SELECT COUNT(*) AS c FROM daily_tasks WHERE org_id = 1").fetchone()["c"]
    assert after == before, "page loads must not auto-generate schedules"


def test_past_date_move_is_rejected():
    """Moving a task to a past date must fail and leave the task unchanged."""
    client = app_module.app.test_client()
    platform_id = _first_org_platform()
    assert platform_id, "organization needs at least one active platform"
    future = "2097-06-15"
    created = client.post("/api/tasks", json={"task_date": future, "platform_id": platform_id})
    assert created.status_code in (200, 409), created.get_data(as_text=True)
    task_id = created.get_json()["id"]
    try:
        moved = client.post(f"/api/task/{task_id}", json={"task_date": "2000-01-01"})
        assert moved.status_code == 409
        assert "past" in moved.get_json()["error"].lower()
        detail = client.get(f"/api/task/{task_id}").get_json()
        assert detail["task_date"] == future
    finally:
        client.delete(f"/api/task/{task_id}")


def test_platform_toggle_and_template_preserve_scheduled_tasks():
    """Pausing a platform must not remove historical tasks; template saves roundtrip."""
    client = app_module.app.test_client()
    with app_module.app.app_context():
        db = app_module.get_db()
        platform = db.execute(
            "SELECT id, active, default_content FROM platforms "
            "WHERE org_id = 1 AND active = 1 ORDER BY id LIMIT 1"
        ).fetchone()
        assert platform is not None
        before = db.execute(
            "SELECT COUNT(*) AS c FROM daily_tasks WHERE platform_id = ? AND deleted = 0",
            (platform["id"],),
        ).fetchone()["c"]
    pid = platform["id"]
    original_content = platform["default_content"]

    saved = client.post(f"/api/platforms/{pid}/template", json={"default_content": original_content})
    assert saved.status_code == 200
    assert saved.get_json()["ok"] is True

    paused = client.post(f"/api/platforms/{pid}/toggle")
    assert paused.status_code == 200
    assert paused.get_json()["active"] == 0
    with app_module.app.app_context():
        after = app_module.get_db().execute(
            "SELECT COUNT(*) AS c FROM daily_tasks WHERE platform_id = ? AND deleted = 0",
            (pid,),
        ).fetchone()["c"]
    assert after == before, "pausing must not delete existing tasks"

    resumed = client.post(f"/api/platforms/{pid}/toggle")
    assert resumed.status_code == 200
    assert resumed.get_json()["active"] == 1


def test_platform_data_is_org_scoped():
    """Platform operational data must never leak across organizations."""
    client = app_module.app.test_client()
    name = "QA Isolation Org " + str(os.getpid())
    created = client.post("/api/orgs", json={"name": name})
    assert created.status_code == 200, created.get_data(as_text=True)
    temp_id = created.get_json()["id"]
    try:
        with app_module.app.app_context():
            db = app_module.get_db()
            temp_platforms = [
                r["id"] for r in db.execute(
                    "SELECT id FROM platforms WHERE org_id = ?", (temp_id,)
                ).fetchall()
            ]
        assert temp_platforms
        org1_body = client.get("/org/1/platforms").get_data(as_text=True)
        for pid in temp_platforms:
            assert f'data-platform-id="{pid}"' not in org1_body
        temp_body = client.get(f"/org/{temp_id}/platforms").get_data(as_text=True)
        for pid in temp_platforms:
            assert f'data-platform-id="{pid}"' in temp_body
    finally:
        client.delete(f"/api/orgs/{temp_id}")
