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


def test_idea_drawer_fields_can_be_saved_after_creation():
    """All planning fields, including pillars and formats, persist for editable ideas."""
    client = app_module.app.test_client()
    idea_id = _create_test_idea(
        client, "Editable idea drawer fields",
        "A draft used to verify the idea drawer saves every planning field.",
        tags="original",
    )
    try:
        payload = {
            "target_audience": "Small business owners, Operations managers",
            "campaign": "Brand awareness, Customer education",
            "objective": "Build trust and credibility, Educate the audience",
            "content_angle": "How-to / tutorial, Myth vs. reality",
            "tags": "Operations, Customer service, Tips",
            "pillar": "SME Growth, Operations",
            "format": "Carousel, Video",
        }
        saved = client.post(f"/api/ideas/{idea_id}", json=payload)
        assert saved.status_code == 200, saved.get_data(as_text=True)
        idea = saved.get_json()["idea"]
        for field, expected in payload.items():
            assert idea[field] == expected
    finally:
        _delete_test_idea(client, idea_id)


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


# ---------------------------------------------------------------------------
# Ideas → platform content package generation
# ---------------------------------------------------------------------------

def _create_test_idea(client, title, description, tags="", pillar="SME Growth"):
    resp = client.post("/api/ideas", json={
        "title": title,
        "description": description,
        "status": "idea",
        "priority": "medium",
        "pillar": pillar,
        "tags": tags,
    })
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()["idea"]["id"]


def _delete_test_idea(client, idea_id):
    with app_module.app.app_context():
        db = app_module.get_db()
        db.execute(
            "DELETE FROM content_generation_history WHERE task_id IN "
            "(SELECT id FROM daily_tasks WHERE idea_id = ?)",
            (idea_id,),
        )
        db.execute("DELETE FROM content_idea_usage WHERE idea_id = ?", (idea_id,))
        db.execute("DELETE FROM daily_tasks WHERE idea_id = ?", (idea_id,))
        db.execute("DELETE FROM content_ideas WHERE id = ?", (idea_id,))
        db.commit()


def test_idea_package_preview_uses_source_idea_and_spreads_dates():
    """Preview generation must use the selected idea, exclude unsuitable platforms, and spread dates."""
    client = app_module.app.test_client()
    title = "How local shops can spot stock-outs before customers do"
    idea_id = _create_test_idea(
        client, title,
        "A practical look at early stock-out detection for minimarts and hardware stores.",
        tags="retail, operations, inventory",
    )
    try:
        resp = client.post("/api/ideas/generate-package", json={
            "idea_ids": [idea_id],
            "start": "2097-01-04",
            "end": "2097-03-01",
            "max_per_day": 1,
            "max_platforms_per_idea": 8,
        })
        assert resp.status_code == 200, resp.get_data(as_text=True)
        data = resp.get_json()
        pieces = data["pieces"]
        assert pieces, "expected generated pieces"
        assert data["group_id"]
        assert all(piece["idea_id"] == idea_id for piece in pieces)
        assert all("stock-out" in (piece.get("content") or "").lower() or "stock-outs" in (piece.get("content") or "").lower() for piece in pieces)
        names = {piece["platform_name"] for piece in pieces}
        for unsuitable in ("GitHub", "Dev.to", "Hacker News", "Product Hunt"):
            assert unsuitable not in names, f"{unsuitable} should be excluded for a non-technical idea"
        dates = [piece["task_date"] for piece in pieces]
        assert all(dates), "every preview piece must have a proposed date"
        assert len(set(dates)) == len(dates), "max_per_day=1 should spread pieces across distinct dates"
        # Preview must not insert anything.
        with app_module.app.app_context():
            db = app_module.get_db()
            count = db.execute(
                "SELECT COUNT(*) AS c FROM daily_tasks WHERE content_group = ?",
                (data["group_id"],),
            ).fetchone()["c"]
        assert count == 0
    finally:
        _delete_test_idea(client, idea_id)


def test_idea_package_insert_links_tasks_and_does_not_overwrite():
    """Approved pieces insert into the calendar, link to the idea, and never overwrite existing tasks."""
    client = app_module.app.test_client()
    idea_id = _create_test_idea(
        client, "QueueKeeper reduces manual follow-up in busy shops",
        "A simple operating pattern for following up on customer requests without relying on memory.",
        tags="operations, customer service",
    )
    try:
        preview = client.post("/api/ideas/generate-package", json={
            "idea_ids": [idea_id],
            "start": "2097-04-01",
            "end": "2097-05-01",
            "max_per_day": 1,
            "max_platforms_per_idea": 3,
        }).get_json()
        pieces = preview["pieces"][:2]
        assert len(pieces) == 2
        with app_module.app.app_context():
            db = app_module.get_db()
            before_existing = db.execute(
                "SELECT COUNT(*) AS c FROM daily_tasks WHERE org_id = 1 AND deleted = 0"
            ).fetchone()["c"]

        inserted = client.post("/api/ideas/insert-package", json={
            "group_id": preview["group_id"],
            "pieces": pieces,
        })
        assert inserted.status_code == 200, inserted.get_data(as_text=True)
        result = inserted.get_json()
        assert result["count"] == 2, result
        assert not result["conflicts"]

        with app_module.app.app_context():
            db = app_module.get_db()
            rows = db.execute(
                "SELECT id, idea_id, content_group, status, task_date FROM daily_tasks "
                "WHERE content_group = ? AND deleted = 0",
                (preview["group_id"],),
            ).fetchall()
            assert len(rows) == 2
            assert all(row["idea_id"] == idea_id for row in rows)
            assert all(row["status"] == "pending" for row in rows)
            usage = db.execute(
                "SELECT COUNT(*) AS c FROM content_idea_usage WHERE idea_id = ?",
                (idea_id,),
            ).fetchone()["c"]
            assert usage == 2
            idea = db.execute(
                "SELECT status, converted_task_id FROM content_ideas WHERE id = ?", (idea_id,)
            ).fetchone()
            assert idea["status"] == "scheduled"
            assert idea["converted_task_id"]
            after_existing = db.execute(
                "SELECT COUNT(*) AS c FROM daily_tasks WHERE org_id = 1 AND deleted = 0"
            ).fetchone()["c"]
        assert after_existing == before_existing + 2

        # Re-inserting the same pieces must conflict rather than overwrite.
        duplicate = client.post("/api/ideas/insert-package", json={
            "group_id": preview["group_id"],
            "pieces": pieces,
        }).get_json()
        assert duplicate["count"] == 0
        assert len(duplicate["conflicts"]) == 2
    finally:
        _delete_test_idea(client, idea_id)


def test_idea_package_platform_suitability_for_technical_ideas():
    """Technical ideas can use developer platforms; non-technical ideas cannot."""
    client = app_module.app.test_client()
    with app_module.app.app_context():
        db = app_module.get_db()
        github = db.execute("SELECT id FROM platforms WHERE org_id = 1 AND name = 'GitHub'").fetchone()
        assert github is not None
        github_id = github["id"]

    technical_id = _create_test_idea(
        client, "Shipping an API integration without breaking existing workflows",
        "A developer-focused note on API design, versioning and safe system integration.",
        tags="software, API, engineering",
    )
    nontechnical_id = _create_test_idea(
        client, "A better way to run weekend promotions for retail shops",
        "A practical marketing note for local shop owners.",
        tags="retail, marketing",
    )
    try:
        technical = client.post("/api/ideas/generate-package", json={
            "idea_ids": [technical_id],
            "platform_ids": [github_id],
            "start": "2097-06-01",
            "end": "2097-06-20",
            "max_per_day": 1,
        }).get_json()
        assert technical["pieces"], technical
        assert technical["pieces"][0]["platform_name"] == "GitHub"

        nontechnical = client.post("/api/ideas/generate-package", json={
            "idea_ids": [nontechnical_id],
            "platform_ids": [github_id],
            "start": "2097-06-01",
            "end": "2097-06-20",
            "max_per_day": 1,
        }).get_json()
        assert not nontechnical["pieces"], nontechnical
        assert nontechnical["excluded_platforms"]
    finally:
        _delete_test_idea(client, technical_id)
        _delete_test_idea(client, nontechnical_id)


def test_idea_package_generate_piece_regenerates_single_version():
    """Individual piece regeneration returns fresh content for the selected idea/platform."""
    client = app_module.app.test_client()
    idea_id = _create_test_idea(
        client, "A calmer way to handle month-end reconciliation",
        "A practical operations note for finance and shop managers who reconcile manually.",
        tags="operations, finance",
    )
    try:
        with app_module.app.app_context():
            db = app_module.get_db()
            platform = db.execute(
                "SELECT id FROM platforms WHERE org_id = 1 AND name = 'LinkedIn' LIMIT 1"
            ).fetchone()
        assert platform is not None
        first = client.post("/api/ideas/generate-piece", json={
            "idea_id": idea_id, "platform_id": platform["id"], "variant": 11,
        })
        second = client.post("/api/ideas/generate-piece", json={
            "idea_id": idea_id, "platform_id": platform["id"], "variant": 99,
        })
        assert first.status_code == 200, first.get_data(as_text=True)
        assert second.status_code == 200, second.get_data(as_text=True)
        a = first.get_json()["piece"]
        b = second.get_json()["piece"]
        assert a["idea_id"] == idea_id
        assert a["platform_id"] == platform["id"]
        assert a["content"]
        assert a["content"] != b["content"], "different variants should produce different copy"
        missing = client.post("/api/ideas/generate-piece", json={
            "idea_id": 999999, "platform_id": platform["id"],
        })
        assert missing.status_code == 404
    finally:
        _delete_test_idea(client, idea_id)


def test_idea_package_uses_matching_knowledge_base_documents():
    """Relevant knowledge-base text should be used as grounding when available."""
    client = app_module.app.test_client()
    token = "CESInventoryGuard"
    with app_module.app.app_context():
        db = app_module.get_db()
        cur = db.execute(
            "INSERT INTO company_documents "
            "(org_id, filename, original_filename, file_path, file_type, file_size, title, description, category, extracted_text, extraction_status, created_at, updated_at) "
            "VALUES (1, 'inventory_guard.txt', 'inventory_guard.txt', '', 'txt', 0, ?, ?, 'Operations', ?, 'done', ?, ?)",
            (
                "Inventory Guard playbook",
                "Internal inventory operations notes",
                token + " is our internal pattern for spotting stock-out risk before it reaches the shop floor.",
                app_module.datetime.utcnow().isoformat(),
                app_module.datetime.utcnow().isoformat(),
            ),
        )
        doc_id = cur.lastrowid
        db.commit()
    idea_id = _create_test_idea(
        client, "A practical inventory alert pattern for hardware stores",
        "An operations note on catching inventory risk early, before shelves run empty.",
        tags="inventory, operations, retail",
    )
    try:
        data = client.post("/api/ideas/generate-package", json={
            "idea_ids": [idea_id],
            "start": "2097-07-01",
            "end": "2097-07-20",
            "max_per_day": 1,
            "max_platforms_per_idea": 4,
        }).get_json()
        assert data["pieces"], data
        combined = "\n".join(piece.get("content") or "" for piece in data["pieces"])
        assert token in combined, "matching knowledge-base text should appear in the generated package"
    finally:
        _delete_test_idea(client, idea_id)
        with app_module.app.app_context():
            db = app_module.get_db()
            db.execute("DELETE FROM company_documents WHERE id = ?", (doc_id,))
            db.commit()


def test_idea_package_preview_is_deterministic():
    """Identical package requests must produce the same platform order and dates."""
    client = app_module.app.test_client()
    idea_id = _create_test_idea(
        client, "A repeatable scheduling preview for local service teams",
        "An operations note about planning predictable content slots without random gaps.",
        tags="operations, planning",
    )
    payload = {
        "idea_ids": [idea_id],
        "start": "2098-01-04",
        "end": "2098-02-10",
        "max_per_day": 2,
        "max_platforms_per_idea": 5,
    }
    try:
        first = client.post("/api/ideas/generate-package", json=payload)
        second = client.post("/api/ideas/generate-package", json=payload)
        assert first.status_code == 200, first.get_data(as_text=True)
        assert second.status_code == 200, second.get_data(as_text=True)
        one = first.get_json()
        two = second.get_json()
        assert one["pieces"] and two["pieces"]
        assert [p["platform_name"] for p in one["pieces"]] == [p["platform_name"] for p in two["pieces"]]
        assert [p["task_date"] for p in one["pieces"]] == [p["task_date"] for p in two["pieces"]]
    finally:
        _delete_test_idea(client, idea_id)


def test_idea_package_blocks_repeating_idea_on_same_platform():
    """An idea/platform pair can only be scheduled once, even on another date."""
    client = app_module.app.test_client()
    idea_id = _create_test_idea(
        client, "One-time launch notes for a neighbourhood tool library",
        "A launch story that should not be published twice on the same channel.",
        tags="launch, community",
    )
    with app_module.app.app_context():
        db = app_module.get_db()
        platform = db.execute(
            "SELECT id FROM platforms WHERE org_id = 1 AND name = 'LinkedIn' LIMIT 1"
        ).fetchone()
        assert platform is not None
    payload = {
        "idea_ids": [idea_id],
        "platform_ids": [platform["id"]],
        "start": "2098-03-01",
        "end": "2098-03-10",
        "max_per_day": 1,
    }
    try:
        preview = client.post("/api/ideas/generate-package", json=payload).get_json()
        piece = preview["pieces"][0]
        inserted = client.post("/api/ideas/insert-package", json={
            "group_id": preview["group_id"],
            "pieces": [piece],
            "window_end": preview["window"]["end"],
            "max_per_day": 1,
        }).get_json()
        assert inserted["count"] == 1, inserted

        repeat = client.post("/api/ideas/generate-package", json=payload).get_json()
        assert repeat["pieces"], repeat
        repeated = repeat["pieces"][0]
        assert repeated["task_date"] == ""
        assert repeated["scheduling_conflict"] == "This idea is already scheduled on this platform."
        assert any("already scheduled" in item.get("reason", "") for item in repeat["conflicts"])
    finally:
        _delete_test_idea(client, idea_id)


def test_idea_package_insert_moves_incoming_conflict_past_window():
    """A newer piece moves forward past the window end when its date is taken."""
    client = app_module.app.test_client()
    idea_id = _create_test_idea(
        client, "A calm handover checklist for weekend support shifts",
        "A practical checklist for keeping customer support consistent across shifts.",
        tags="operations, support",
    )
    blocker_id = _create_test_idea(
        client, "Existing handover content already on the calendar",
        "A placeholder idea used to occupy a calendar slot during the test.",
        tags="operations, support",
    )
    with app_module.app.app_context():
        db = app_module.get_db()
        platform = db.execute(
            "SELECT id FROM platforms WHERE org_id = 1 AND name = 'LinkedIn' LIMIT 1"
        ).fetchone()
        assert platform is not None
    payload = {
        "idea_ids": [idea_id],
        "platform_ids": [platform["id"]],
        "start": "2098-04-01",
        "end": "2098-04-01",
        "max_per_day": 1,
    }
    try:
        preview = client.post("/api/ideas/generate-package", json=payload).get_json()
        piece = preview["pieces"][0]
        original_date = piece["task_date"]
        assert original_date == "2098-04-01"
        with app_module.app.app_context():
            db = app_module.get_db()
            db.execute(
                "INSERT INTO daily_tasks (org_id, task_date, platform_id, idea_id, status, title, content) "
                "VALUES (1, ?, ?, ?, 'pending', 'Existing entry', 'Existing content')",
                (original_date, platform["id"], blocker_id),
            )
            db.commit()

        result = client.post("/api/ideas/insert-package", json={
            "group_id": preview["group_id"],
            "pieces": [piece],
            "window_end": preview["window"]["end"],
            "max_per_day": 1,
        }).get_json()
        assert result["count"] == 1, result
        inserted = result["inserted"][0]
        assert inserted["moved"] is True
        assert inserted["original_date"] == original_date
        assert inserted["task_date"] > preview["window"]["end"]
        with app_module.app.app_context():
            db = app_module.get_db()
            old = db.execute(
                "SELECT COUNT(*) AS c FROM daily_tasks WHERE org_id = 1 AND task_date = ? AND platform_id = ?",
                (original_date, platform["id"]),
            ).fetchone()["c"]
            assert old == 1, "the existing task must not be moved or overwritten"
    finally:
        _delete_test_idea(client, idea_id)
        _delete_test_idea(client, blocker_id)


def test_idea_package_treats_duplicate_platform_names_as_one_slot():
    """Two platform records with the same name cannot share a date."""
    client = app_module.app.test_client()
    idea_id = _create_test_idea(
        client, "A weekly operations digest for growing service businesses",
        "A practical digest idea with enough substance for any general channel.",
        tags="operations, planning",
    )
    duplicate_id = None
    try:
        with app_module.app.app_context():
            db = app_module.get_db()
            linkedin = db.execute(
                "SELECT * FROM platforms WHERE org_id = 1 AND name = 'LinkedIn' LIMIT 1"
            ).fetchone()
            assert linkedin is not None
            cur = db.execute(
                "INSERT INTO platforms (org_id, name, format, frequency, best_time, tier, default_content) "
                "VALUES (1, 'LinkedIn', ?, ?, ?, ?, ?)",
                (
                    linkedin["format"], linkedin["frequency"], linkedin["best_time"],
                    linkedin["tier"], linkedin["default_content"],
                ),
            )
            duplicate_id = cur.lastrowid
            db.commit()
        preview = client.post("/api/ideas/generate-package", json={
            "idea_ids": [idea_id],
            "platform_ids": [linkedin["id"], duplicate_id],
            "start": "2098-05-01",
            "end": "2098-05-10",
            "max_per_day": 2,
        }).get_json()
        pieces = [p for p in preview["pieces"] if p["platform_name"] == "LinkedIn"]
        assert len(pieces) == 2, preview
        assert pieces[0]["task_date"] != pieces[1]["task_date"]
    finally:
        _delete_test_idea(client, idea_id)
        if duplicate_id:
            with app_module.app.app_context():
                db = app_module.get_db()
                db.execute("DELETE FROM platforms WHERE id = ?", (duplicate_id,))
                db.commit()


def test_task_generation_uses_linked_idea():
    """The existing task drawer generation must use the task's linked idea, not weekly_plan."""
    client = app_module.app.test_client()
    token = "LinkedIdeaToken"
    idea_id = _create_test_idea(
        client, token + " customer follow-up system for growing shops",
        "A practical note on replacing manual follow-up with a simple automated workflow.",
        tags="operations, customer service",
    )
    task_id = None
    try:
        with app_module.app.app_context():
            db = app_module.get_db()
            platform = db.execute(
                "SELECT id FROM platforms WHERE org_id = 1 AND name = 'LinkedIn' LIMIT 1"
            ).fetchone()
            assert platform is not None
        created = client.post(f"/api/ideas/{idea_id}/create-content", json={
            "platform_id": platform["id"],
            "task_date": "2097-11-03",
        })
        assert created.status_code == 200, created.get_data(as_text=True)
        task_id = created.get_json()["task_id"]

        generated = client.post(f"/api/task/{task_id}/generate", json={})
        assert generated.status_code == 200, generated.get_data(as_text=True)
        data = generated.get_json()
        assert data["ok"] is True
        assert data["idea_source"].startswith("idea #")
        content = data["content"]
        assert token in (content.get("title") or "") or token in (content.get("main_content") or "")
        assert data["version"] >= 1
        with app_module.app.app_context():
            db = app_module.get_db()
            history = db.execute(
                "SELECT COUNT(*) AS c FROM content_generation_history WHERE task_id = ?",
                (task_id,),
            ).fetchone()["c"]
            assert history >= 1
    finally:
        if task_id:
            client.delete(f"/api/task/{task_id}")
        _delete_test_idea(client, idea_id)


def _reset_llm_settings(client):
    client.post(
        "/api/orgs/1/generation-settings",
        json={
            "llm_enabled": 0,
            "llm_provider": "openai",
            "llm_base_url": "",
            "llm_model": "",
            "llm_clear_api_key": True,
            "llm_use_content": 1,
            "llm_use_ideas": 1,
            "llm_use_intelligence": 1,
        },
    )


def test_llm_settings_encrypt_store_and_export_redaction():
    """API keys are encrypted at rest, masked in reads, and stripped from exports."""
    client = app_module.app.test_client()
    secret = "oc_sk_test_secret_value_1234"
    try:
        saved = client.post(
            "/api/orgs/1/generation-settings",
            json={
                "llm_enabled": 1,
                "llm_provider": "opencode-go",
                "llm_base_url": "https://opencode.ai/inference/go/openai/v1",
                "llm_model": "deepseek-v4-pro",
                "llm_api_key": secret,
            },
        )
        assert saved.status_code == 200, saved.get_data(as_text=True)
        settings = client.get("/api/orgs/1/generation-settings").get_json()["settings"]
        assert settings["llm_api_key"] == ""
        assert settings["llm_api_key_set"] is True
        assert settings["llm_provider"] == "opencode-go"
        assert secret not in json.dumps(settings)
        assert settings["llm_api_key_masked"].endswith("1234")

        with app_module.app.app_context():
            db = app_module.get_db()
            row = db.execute(
                "SELECT llm_api_key FROM generation_settings WHERE org_id = 1"
            ).fetchone()
        assert row["llm_api_key"].startswith("enc:v1:")
        assert secret not in row["llm_api_key"]

        export = client.get("/api/orgs/1/export").get_json()
        exported_settings = export["generation_settings"][0]
        assert exported_settings["llm_api_key"] == ""
        assert secret not in json.dumps(export)
    finally:
        _reset_llm_settings(client)


def test_llm_test_endpoint_validates_configuration():
    """The connection test refuses to call a provider without a model."""
    client = app_module.app.test_client()
    try:
        _reset_llm_settings(client)
        response = client.post("/api/orgs/1/llm/test", json={})
        assert response.status_code == 400
        assert "model" in response.get_json()["error"].lower()
    finally:
        _reset_llm_settings(client)


def test_completed_task_captures_content_knowledge():
    """Marking a task done stores its content once, even across toggles."""
    client = app_module.app.test_client()
    task_id = None
    try:
        created = client.post(
            "/api/tasks",
            json={
                "platform_id": 2,
                "title": "Quantum gardening playbook",
                "content": "A quantum gardening workflow that removes manual steps.",
            },
        )
        assert created.status_code == 200, created.get_data(as_text=True)
        task_id = created.get_json()["id"]
        assert client.post(f"/api/toggle/{task_id}").status_code == 200
        with app_module.app.app_context():
            db = app_module.get_db()
            rows = db.execute(
                "SELECT * FROM content_knowledge WHERE task_id = ?", (task_id,)
            ).fetchall()
        assert len(rows) == 1
        assert "quantum gardening" in rows[0]["content"].lower()
        assert rows[0]["platform"]

        client.post(f"/api/toggle/{task_id}")
        client.post(f"/api/toggle/{task_id}")
        with app_module.app.app_context():
            db = app_module.get_db()
            count = db.execute(
                "SELECT COUNT(*) AS c FROM content_knowledge WHERE task_id = ?", (task_id,)
            ).fetchone()["c"]
        assert count == 1
    finally:
        with app_module.app.app_context():
            db = app_module.get_db()
            if task_id:
                db.execute("DELETE FROM daily_tasks WHERE id = ?", (task_id,))
            db.execute("DELETE FROM content_knowledge WHERE org_id = 1 AND title = ?", ("Quantum gardening playbook",))
            db.commit()


def test_approved_content_is_retrievable_as_knowledge():
    """Approved content joins the knowledge retrieval pool."""
    from content_engine import idea_package
    client = app_module.app.test_client()
    task_id = None
    try:
        created = client.post(
            "/api/tasks",
            json={
                "platform_id": 2,
                "title": "Zephyr analytics launch",
                "content": "How the Zephyr analytics launch changes reporting for small teams.",
            },
        )
        task_id = created.get_json()["id"]
        client.post(f"/api/toggle/{task_id}")
        with app_module.app.app_context():
            db = app_module.get_db()
            result = idea_package.retrieve_knowledge(
                db, 1, {"title": "Zephyr analytics launch", "description": "analytics reporting"}
            )
        approved = [d for d in result["documents"] if d.get("kind") == "approved"]
        assert approved, "approved content should be retrievable"
        assert any(source.get("kind") == "approved" for source in result["sources"])
    finally:
        with app_module.app.app_context():
            db = app_module.get_db()
            if task_id:
                db.execute("DELETE FROM daily_tasks WHERE id = ?", (task_id,))
            db.execute("DELETE FROM content_knowledge WHERE org_id = 1 AND title = ?", ("Zephyr analytics launch",))
            db.commit()


def test_intelligence_endpoints_require_llm():
    """On-demand intelligence endpoints explain that LLM access is disabled."""
    client = app_module.app.test_client()
    try:
        _reset_llm_settings(client)
        response = client.post("/api/orgs/1/intelligence/enrich", json={})
        assert response.status_code == 400
        assert "AI configuration" in response.get_json()["error"]
    finally:
        _reset_llm_settings(client)


def test_intelligence_enrich_updates_signal(monkeypatch):
    """A mocked provider response is persisted to LLM enrichment columns."""
    client = app_module.app.test_client()
    activity_id = None
    try:
        client.post(
            "/api/orgs/1/generation-settings",
            json={
                "llm_enabled": 1,
                "llm_provider": "ollama",
                "llm_base_url": "http://localhost:11434/v1",
                "llm_model": "test-model",
                "llm_use_intelligence": 1,
            },
        )
        with app_module.app.app_context():
            db = app_module.get_db()
            cur = db.execute(
                "INSERT INTO global_activities (title, description, category, status) VALUES (?, ?, ?, 'active')",
                ("Test AI signal", "A description for the AI test.", "technology"),
            )
            activity_id = cur.lastrowid
            db.commit()

        class DummyResult:
            model = "test-model"
            tokens_in = 3
            tokens_out = 5

        def fake_complete_json(settings, system, user, fallback=None, max_tokens=None):
            return (
                {
                    "items": [{
                        "id": activity_id,
                        "summary": "AI summary of the signal.",
                        "category": "technology",
                        "subcategory": "ai",
                        "impact_type": "technology",
                        "entities": ["Acme"],
                        "importance": 82,
                    }]
                },
                DummyResult(),
            )

        monkeypatch.setattr(app_module.intelligence_ai, "complete_json", fake_complete_json)
        response = client.post(
            "/api/orgs/1/intelligence/enrich", json={"activity_ids": [activity_id]}
        )
        assert response.status_code == 200, response.get_data(as_text=True)
        assert response.get_json()["updated"] == 1
        with app_module.app.app_context():
            db = app_module.get_db()
            row = db.execute(
                "SELECT llm_summary, llm_importance, llm_entities FROM global_activities WHERE id = ?",
                (activity_id,),
            ).fetchone()
            usage = db.execute(
                "SELECT COUNT(*) AS c FROM llm_usage_log WHERE org_id = 1 AND feature = 'intelligence'"
            ).fetchone()["c"]
        assert row["llm_summary"] == "AI summary of the signal."
        assert row["llm_importance"] == 82
        assert "Acme" in row["llm_entities"]
        assert usage >= 1
    finally:
        with app_module.app.app_context():
            db = app_module.get_db()
            if activity_id:
                db.execute("DELETE FROM global_activities WHERE id = ?", (activity_id,))
            db.execute("DELETE FROM llm_usage_log WHERE org_id = 1 AND feature = 'intelligence'")
            db.commit()
        _reset_llm_settings(client)


def test_llm_provider_extracts_json_from_fences():
    from content_engine.llm_provider import extract_json
    assert extract_json('```json\n{"ok": true}\n```') == {"ok": True}
    assert extract_json('Here is the result: {"count": 2}') == {"count": 2}
    assert extract_json("not json") is None


def _perf_test_task(client, day="2033-02-01"):
    platform_id = _first_org_platform()
    iso = _free_future_task_slot(platform_id, day)
    resp = client.post("/api/tasks", json={
        "task_date": iso, "platform_id": platform_id,
        "title": "Performance test task", "content": "Creative copy for performance report",
    })
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()["id"], iso


def _cleanup_perf_task(task_id):
    with app_module.app.app_context():
        db = app_module.get_db()
        for row in db.execute(
            "SELECT file_path FROM task_performance_images WHERE task_id = ?", (task_id,)
        ).fetchall():
            try:
                if row["file_path"] and os.path.exists(row["file_path"]):
                    os.remove(row["file_path"])
            except OSError:
                pass
        for table in (
            "task_performance_images", "task_performance_daily",
            "task_performance_entries", "task_boost_profiles",
        ):
            db.execute(f"DELETE FROM {table} WHERE task_id = ?", (task_id,))
        db.execute("DELETE FROM daily_tasks WHERE id = ?", (task_id,))
        db.commit()


def test_task_performance_manual_boost_report_and_exports():
    """Manual snapshots, boost targets and PDF/Excel exports work end to end."""
    client = app_module.app.test_client()
    task_id, _day = _perf_test_task(client)
    try:
        resp = client.post(f"/api/task/{task_id}/performance", json={
            "entry_date": "2033-02-02",
            "spend": "12.5", "impressions": "1000", "reach": "800",
            "clicks": "25", "link_clicks": "20", "reactions": "40",
            "comments": "5", "shares": "2", "saves": "3",
            "messages_started": "4", "whatsapp_conversations": "3",
            "leads": "2", "conversions": "1", "revenue": "50",
            "notes": "First check-in",
        })
        assert resp.status_code == 200, resp.get_data(as_text=True)
        payload = resp.get_json()["performance"]
        summary = payload["summary"]
        assert summary["source"] == "manual"
        metrics = summary["metrics"]
        assert metrics["impressions"] == 1000
        assert metrics["reach"] == 800
        assert metrics["engagements"] == 50
        assert metrics["messages_started"] == 4
        assert metrics["whatsapp_conversations"] == 3
        assert metrics["ctr"] == 2.5
        assert summary["status"]["label"] == "Not set"

        boost = client.post(f"/api/task/{task_id}/boost-profile", json={
            "provider": "meta", "external_ad_id": "123456789",
            "objective": "awareness", "manual_status": "active",
            "start_date": "2033-02-02", "end_date": "2033-02-10",
            "budget": "100", "currency": "USD",
            "target_metric": "reach", "target_value": "2000",
        })
        assert boost.status_code == 200, boost.get_data(as_text=True)
        boost_data = boost.get_json()
        assert boost_data["profile"]["manual_status"] == "active"
        assert boost_data["performance"]["summary"]["status"]["label"] == "Active"
        assert boost_data["performance"]["summary"]["targets"]

        second = client.post(f"/api/task/{task_id}/performance", json={
            "entry_date": "2033-02-05",
            "spend": "30", "impressions": "2500", "reach": "1900",
            "clicks": "60", "reactions": "80", "comments": "10",
            "shares": "5", "saves": "5", "whatsapp_conversations": "7",
        })
        assert second.status_code == 200, second.get_data(as_text=True)
        latest = client.get(f"/api/task/{task_id}/performance").get_json()
        assert latest["summary"]["metrics"]["reach"] == 1900
        assert latest["summary"]["metrics"]["whatsapp_conversations"] == 7
        assert latest["summary"]["targets"][0]["pct"] > 0
        body = client.get(f"/org/1/task/{task_id}/report").get_data(as_text=True)
        for text in ("Content Performance Report", "Download PDF", "Executive summary",
                     "Key performance indicators", "Performance history",
                     "Key observations", "WhatsApp conversations", "Performance test task"):
            assert text in body, f"Missing report section: {text}"

        pdf = client.get(f"/org/1/task/{task_id}/report.pdf")
        assert pdf.status_code == 200, pdf.get_data(as_text=True)
        assert pdf.data.startswith(b"%PDF")
        assert "attachment; filename=" in pdf.headers["Content-Disposition"]

        xlsx = client.get(f"/org/1/task/{task_id}/report.xlsx")
        assert xlsx.status_code == 200, xlsx.get_data(as_text=True)
        assert xlsx.data.startswith(b"PK")
        from openpyxl import load_workbook
        workbook = load_workbook(io.BytesIO(xlsx.data), read_only=True)
        for sheet in ("Summary", "Performance", "Breakdowns", "Timeline", "Media"):
            assert sheet in workbook.sheetnames

        invalid = client.post(f"/api/task/{task_id}/performance", json={"spend": "-5"})
        assert invalid.status_code == 400
    finally:
        _cleanup_perf_task(task_id)


def test_task_performance_image_upload_toggle_and_report():
    """Images are normalized, auth-served and can be toggled out of reports."""
    from PIL import Image
    client = app_module.app.test_client()
    task_id, _day = _perf_test_task(client)
    image_id = None
    try:
        buffer = io.BytesIO()
        Image.new("RGB", (320, 200), (60, 120, 200)).save(buffer, "PNG")
        buffer.seek(0)
        resp = client.post(
            f"/api/task/{task_id}/performance/images",
            data={"file": (buffer, "meta-dashboard.png"), "caption": "Meta dashboard capture",
                  "include_in_report": "1"},
            content_type="multipart/form-data",
        )
        assert resp.status_code == 200, resp.get_data(as_text=True)
        image = resp.get_json()["image"]
        image_id = image["id"]
        assert image["mime_type"] in ("image/png", "image/jpeg")
        assert image["include_in_report"] == 1
        view = client.get(f"/api/performance-images/{image_id}/view")
        assert view.status_code == 200
        assert view.data.startswith(b"\x89PNG") or view.data.startswith(b"\xff\xd8")
        report = client.get(f"/org/1/task/{task_id}/report")
        assert "Meta dashboard capture" in report.get_data(as_text=True)
        toggle = client.post(f"/api/performance-images/{image_id}", json={
            "include_in_report": False, "caption": "Excluded capture",
        })
        assert toggle.status_code == 200
        excluded = client.get(f"/org/1/task/{task_id}/report").get_data(as_text=True)
        assert "Excluded capture" not in excluded
        xlsx = client.get(f"/org/1/task/{task_id}/report.xlsx")
        assert xlsx.status_code == 200
        pdf = client.get(f"/org/1/task/{task_id}/report.pdf")
        assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
        bad_svg = io.BytesIO(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>")
        resp = client.post(
            f"/api/task/{task_id}/performance/images",
            data={"file": (bad_svg, "bad.svg")}, content_type="multipart/form-data",
        )
        assert resp.status_code == 400
        fake_png = io.BytesIO(b"not really an image")
        resp = client.post(
            f"/api/task/{task_id}/performance/images",
            data={"file": (fake_png, "fake.png")}, content_type="multipart/form-data",
        )
        assert resp.status_code == 400
        deleted = client.delete(f"/api/performance-images/{image_id}")
        assert deleted.status_code == 200
        image_id = None
    finally:
        if image_id:
            client.delete(f"/api/performance-images/{image_id}")
        _cleanup_perf_task(task_id)


def test_performance_meta_sync_and_status(monkeypatch):
    """Meta connector stores encrypted credentials, syncs status/insights and handles errors."""
    client = app_module.app.test_client()
    task_id, _day = _perf_test_task(client)
    raw_token = "meta-secret-token-987654"

    def fake_status(ad_id, token):
        assert ad_id == "555000111"
        assert token == raw_token
        return {"id": ad_id, "name": "Boosted post", "status": "ACTIVE",
                "effective_status": "ACTIVE", "start_time": "", "stop_time": "",
                "created_time": ""}

    def fake_insights(ad_id, token, since=None, until=None):
        return [
            {"metric_date": "2033-02-02", "placement": "", "spend": 10.0,
             "impressions": 1000, "reach": 800, "clicks": 20, "link_clicks": 15,
             "reactions": 30, "comments": 4, "shares": 1, "saves": 2,
             "video_views": 0, "messages_started": 3, "whatsapp_conversations": 0,
             "leads": 1, "conversions": 1, "revenue": 25.0, "engagements": 0},
            {"metric_date": "2033-02-03", "placement": "", "spend": 15.0,
             "impressions": 1500, "reach": 1100, "clicks": 30, "link_clicks": 25,
             "reactions": 45, "comments": 6, "shares": 2, "saves": 3,
             "video_views": 0, "messages_started": 4, "whatsapp_conversations": 2,
             "leads": 2, "conversions": 1, "revenue": 40.0, "engagements": 0},
        ]

    def fake_placements(ad_id, token, since=None, until=None):
        return [
            {"metric_date": "2033-02-02", "placement": "facebook / feed",
             "spend": 6.0, "impressions": 600, "reach": 500, "clicks": 12,
             "link_clicks": 10, "reactions": 18, "comments": 2, "shares": 1,
             "saves": 1, "video_views": 0, "messages_started": 1,
             "whatsapp_conversations": 0, "leads": 0, "conversions": 0,
             "revenue": 0.0, "engagements": 0},
        ]

    try:
        save = client.post("/api/orgs/1/performance-integration", json={
            "provider": "meta", "account_id": "act_123456789",
            "currency": "USD", "access_token": raw_token,
        })
        assert save.status_code == 200, save.get_data(as_text=True)
        integration = save.get_json()["integration"]
        assert integration["connected"] is True
        assert raw_token not in save.get_data(as_text=True)
        assert integration["token_hint"].endswith("7654")
        boost = client.post(f"/api/task/{task_id}/boost-profile", json={
            "provider": "meta", "external_ad_id": "555000111",
            "start_date": "2033-02-01", "end_date": "2033-02-10", "currency": "USD",
        })
        assert boost.status_code == 200, boost.get_data(as_text=True)
        monkeypatch.setattr(app_module, "fetch_ad_status", fake_status)
        monkeypatch.setattr(app_module, "fetch_ad_insights", fake_insights)
        monkeypatch.setattr(app_module, "fetch_placement_insights", fake_placements)
        sync = client.post(f"/api/task/{task_id}/performance/sync")
        assert sync.status_code == 200, sync.get_data(as_text=True)
        sync_data = sync.get_json()
        assert sync_data["sync"]["rows"] >= 3
        performance = sync_data["performance"]
        assert performance["summary"]["source"] == "api"
        metrics = performance["summary"]["metrics"]
        assert metrics["impressions"] == 2500
        assert metrics["reach"] == 1900
        assert metrics["engagements"] == 93
        assert metrics["messages_started"] == 7
        assert metrics["whatsapp_conversations"] == 2
        assert performance["profile"]["api_effective_status"] == "ACTIVE"
        assert performance["summary"]["status"]["label"] == "Active"
        assert performance["summary"]["placements"]
        assert all(row["source"] == "api" for row in performance["summary"]["history"])
        assert raw_token not in sync.get_data(as_text=True)
        sync_all = client.post("/api/orgs/1/performance-integration/sync")
        assert sync_all.status_code == 200
        assert any(item["task_id"] == task_id and item["ok"] for item in sync_all.get_json()["results"])
        end = client.post(f"/api/task/{task_id}/boost-profile", json={"tracking_ended": True})
        assert end.status_code == 200
        skipped = client.post(f"/api/task/{task_id}/performance/sync")
        assert skipped.status_code == 200
        assert skipped.get_json()["sync"]["skipped"] is True
        assert skipped.get_json()["sync"]["rows"] == 0
        client.post(f"/api/task/{task_id}/boost-profile", json={"tracking_ended": False})
        def boom(*args, **kwargs):
            raise app_module.MetaError("Token expired")
        monkeypatch.setattr(app_module, "fetch_ad_status", boom)
        failed = client.post(f"/api/task/{task_id}/performance/sync")
        assert failed.status_code == 502
        assert "Token expired" in failed.get_json()["error"]
        after = client.get(f"/api/task/{task_id}/performance").get_json()
        assert after["profile"]["sync_error"] == "Token expired"
        assert after["summary"]["metrics"]["impressions"] == 2500
    finally:
        with app_module.app.app_context():
            db = app_module.get_db()
            db.execute("DELETE FROM performance_integrations WHERE org_id = 1")
            db.commit()
        _cleanup_perf_task(task_id)


def test_metrics_page_uses_manual_performance_data():
    """Org metrics surface manual performance and label the source instead of unavailable."""
    client = app_module.app.test_client()
    org_name = "Performance Metrics Org 8842"
    created = client.post("/api/orgs", json={"name": org_name})
    assert created.status_code == 200, created.get_data(as_text=True)
    org_id = created.get_json()["id"]
    try:
        client.post("/api/orgs/switch", json={"org_id": org_id})
        with app_module.app.app_context():
            db = app_module.get_db()
            platform_id = db.execute(
                "SELECT id FROM platforms WHERE org_id = ? ORDER BY id LIMIT 1", (org_id,)
            ).fetchone()["id"]
        from datetime import date
        today = date.today().isoformat()
        task = client.post("/api/tasks", json={
            "task_date": today, "platform_id": platform_id,
            "title": "Metrics perf task", "content": "copy",
        })
        assert task.status_code == 200, task.get_data(as_text=True)
        task_id = task.get_json()["id"]
        entry = client.post(f"/api/task/{task_id}/performance", json={
            "entry_date": today, "spend": "20", "impressions": "1200",
            "reach": "900", "clicks": "30", "reactions": "50",
        })
        assert entry.status_code == 200, entry.get_data(as_text=True)
        page = client.get(f"/org/{org_id}/metrics?range=7")
        assert page.status_code == 200
        body = page.get_data(as_text=True)
        assert "Self-reported performance is available" in body
        assert "Measured platform analytics are not connected" not in body
        assert "900" in body
        export = client.get(f"/org/{org_id}/metrics/export.csv?range=7")
        assert export.status_code == 200
        csv_body = export.get_data(as_text=True)
        assert "Reach,900,self-reported" in csv_body
        assert "Impressions,1200,self-reported" in csv_body
        report = client.get(f"/org/{org_id}/task/{task_id}/report")
        assert report.status_code == 200
        pdf = client.get(f"/org/{org_id}/task/{task_id}/report.pdf")
        assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
    finally:
        client.delete(f"/api/orgs/{org_id}")


def test_system_restart_endpoint_schedules_restart(monkeypatch):
    """Restart endpoint responds first and schedules a single self-restart."""
    calls = []
    monkeypatch.setattr(app_module, "_schedule_server_restart", lambda delay=0.9: calls.append(delay))
    app_module._RESTART_STATE["pending"] = False
    client = app_module.app.test_client()
    try:
        first = client.post("/api/system/restart")
        assert first.status_code == 200
        assert first.get_json()["restarting"] is True
        assert len(calls) == 1
        app_module._RESTART_STATE["pending"] = True
        second = client.post("/api/system/restart")
        assert second.status_code == 200
        assert second.get_json().get("already") is True
        assert len(calls) == 1
    finally:
        app_module._RESTART_STATE["pending"] = False


def test_settings_has_restart_control():
    client = app_module.app.test_client()
    resp = client.get("/org/1/settings")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert 'id="settings-restart-server"' in body
    assert "Restart server &amp; app" in body
    assert "settings.js" in body


def test_release_archive_download_uses_supported_accept_header(monkeypatch, tmp_path):
    """GitHub tarball endpoints reject application/octet-stream; download must use */*."""
    import requests

    captured = {}

    class FakeResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_content(self, chunk_size=65536):
            yield b"archive-bytes"

    def fake_get(url, headers=None, **kwargs):
        captured["url"] = url
        captured["headers"] = dict(headers or {})
        return FakeResponse()

    monkeypatch.setattr(requests, "get", fake_get)
    destination = tmp_path / "release.tar.gz"
    app_module._download_release_archive(
        "https://api.github.com/repos/example/repo/tarball/v1.0.0", str(destination)
    )
    assert destination.read_bytes() == b"archive-bytes"
    assert captured["headers"].get("Accept") != "application/octet-stream"
    assert captured["headers"].get("Accept") == "*/*"
