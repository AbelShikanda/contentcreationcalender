"""Pure aggregation and formatting helpers for task performance data."""
from __future__ import annotations

from datetime import date, datetime

METRIC_FIELDS = (
    "spend",
    "impressions",
    "reach",
    "clicks",
    "link_clicks",
    "reactions",
    "comments",
    "shares",
    "saves",
    "video_views",
    "messages_started",
    "whatsapp_conversations",
    "leads",
    "conversions",
    "revenue",
    "engagements",
)

INT_FIELDS = {
    "impressions",
    "reach",
    "clicks",
    "link_clicks",
    "reactions",
    "comments",
    "shares",
    "saves",
    "video_views",
    "messages_started",
    "whatsapp_conversations",
    "leads",
    "conversions",
    "engagements",
}

FLOAT_FIELDS = {"spend", "revenue"}

ACTION_FIELDS = (
    ("reactions", "Likes / reactions"),
    ("comments", "Comments"),
    ("shares", "Shares"),
    ("saves", "Saves"),
    ("video_views", "Video views"),
    ("messages_started", "Messages started"),
    ("whatsapp_conversations", "WhatsApp conversations"),
)

MANUAL_ENTRY_FIELDS = (
    "entry_date",
    "spend",
    "impressions",
    "reach",
    "clicks",
    "link_clicks",
    "reactions",
    "comments",
    "shares",
    "saves",
    "video_views",
    "messages_started",
    "whatsapp_conversations",
    "leads",
    "conversions",
    "revenue",
    "notes",
)

API_EFFECTIVE_STATUS_LABELS = {
    "ACTIVE": ("Active", "green"),
    "PENDING_REVIEW": ("In review", "amber"),
    "PENDING_BILLING_INFO": ("Pending billing", "amber"),
    "PAUSED": ("Paused", "muted"),
    "ADSET_PAUSED": ("Paused (ad set)", "muted"),
    "CAMPAIGN_PAUSED": ("Paused (campaign)", "muted"),
    "ARCHIVED": ("Archived", "muted"),
    "DELETED": ("Deleted", "muted"),
    "DISAPPROVED": ("Disapproved", "red"),
    "REJECTED": ("Rejected", "red"),
    "WITH_ISSUES": ("With issues", "amber"),
    "COMPLETED": ("Completed", "muted"),
}

MANUAL_STATUS_LABELS = {
    "active": ("Active", "green"),
    "paused": ("Paused", "muted"),
    "ended": ("Ended", "muted"),
}


def _get(row, key, default=None):
    if row is None:
        return default
    try:
        if hasattr(row, "keys") and key not in row.keys():
            return default
        return row[key]
    except (KeyError, TypeError, IndexError):
        if isinstance(row, dict):
            return row.get(key, default)
        return default


def _to_float(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value):
    if value is None or value == "":
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def compute_engagements(row):
    component_keys = ("reactions", "comments", "shares", "saves")
    total = 0
    for key in component_keys:
        value = _to_int(_get(row, key))
        if value:
            total += value
    stored = _to_int(_get(row, "engagements"))
    if total == 0 and stored:
        return stored
    return total


def _extract_metrics(row):
    metrics = {}
    for field in METRIC_FIELDS:
        if field == "engagements":
            continue
        raw = _get(row, field)
        if field in INT_FIELDS:
            metrics[field] = _to_int(raw) or 0
        else:
            metrics[field] = round(_to_float(raw) or 0.0, 2)
    metrics["engagements"] = compute_engagements(row)
    return metrics


def _zero_totals():
    return {field: 0 for field in METRIC_FIELDS}


def _add_totals(target, source):
    for field in METRIC_FIELDS:
        if field in FLOAT_FIELDS:
            target[field] = round(float(target.get(field, 0) or 0) + float(source.get(field, 0) or 0), 2)
        else:
            target[field] = int(target.get(field, 0) or 0) + int(source.get(field, 0) or 0)


def _safe_div(numerator, denominator):
    try:
        if not denominator:
            return None
        return float(numerator) / float(denominator)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _pct(numerator, denominator):
    ratio = _safe_div(numerator, denominator)
    return round(ratio * 100, 1) if ratio is not None else None


def derive_metrics(totals):
    totals = dict(_zero_totals(), **(totals or {}))
    impressions = int(totals.get("impressions") or 0)
    reach = int(totals.get("reach") or 0)
    clicks = int(totals.get("clicks") or 0)
    link_clicks = int(totals.get("link_clicks") or 0)
    engagements = int(totals.get("engagements") or 0)
    leads = int(totals.get("leads") or 0)
    conversions = int(totals.get("conversions") or 0)
    spend = float(totals.get("spend") or 0)
    revenue = float(totals.get("revenue") or 0)

    cost_per_result = None
    if conversions and spend:
        cost_per_result = spend / conversions
    elif leads and spend:
        cost_per_result = spend / leads

    derived = {
        "impressions": impressions,
        "reach": reach,
        "clicks": clicks,
        "link_clicks": link_clicks,
        "engagements": engagements,
        "spend": round(spend, 2),
        "revenue": round(revenue, 2),
        "ctr": _pct(clicks, impressions),
        "link_ctr": _pct(link_clicks, impressions),
        "cpc": round(spend / clicks, 2) if clicks and spend else None,
        "cpm": round((spend / impressions) * 1000, 2) if impressions and spend else None,
        "engagement_rate": _pct(engagements, reach or impressions),
        "cost_per_result": round(cost_per_result, 2) if cost_per_result is not None else None,
        "cost_per_lead": round(spend / leads, 2) if leads and spend else None,
        "roas": round(revenue / spend, 2) if spend and revenue else None,
        "frequency": round(impressions / reach, 2) if reach else None,
    }
    merged = dict(totals)
    merged.update(derived)
    return merged


def format_number(value):
    if value is None or value == "":
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if abs(number - round(number)) < 1e-9:
        return f"{int(round(number)):,}"
    return f"{number:,.2f}"


def format_money(value, currency=""):
    if value is None or value == "":
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    symbol = (currency or "").strip()
    prefix = f"{symbol} " if symbol and len(symbol) <= 4 else ""
    return f"{prefix}{number:,.2f}"


def format_pct(value):
    if value is None or value == "":
        return "—"
    try:
        return f"{float(value):,.1f}%"
    except (TypeError, ValueError):
        return "—"


def _row_date(row):
    value = _get(row, "entry_date") or ""
    if not value:
        recorded = _get(row, "recorded_at") or ""
        value = str(recorded)[:10]
    return value or date.today().isoformat()


def _api_row_date(row):
    return str(_get(row, "metric_date") or _get(row, "date") or "")[:10]


def _sort_manual(entries):
    def key(row):
        day = _row_date(row)
        try:
            idx = int(_get(row, "id") or 0)
        except (TypeError, ValueError):
            idx = 0
        return (day, idx)
    return sorted(entries or [], key=key)


def _main_api_rows(daily_rows):
    rows = []
    for row in daily_rows or []:
        placement = str(_get(row, "placement") or "").strip()
        if not placement:
            rows.append(row)
    rows.sort(key=lambda row: (_api_row_date(row), int(_get(row, "id") or 0)))
    return rows


def _placement_rows(daily_rows):
    groups = {}
    for row in daily_rows or []:
        placement = str(_get(row, "placement") or "").strip()
        if not placement:
            continue
        entry = groups.setdefault(placement, _zero_totals())
        _add_totals(entry, _extract_metrics(row))
    result = []
    for name, totals in groups.items():
        totals = derive_metrics(totals)
        totals["name"] = name
        result.append(totals)
    result.sort(key=lambda item: (item.get("impressions") or 0, item.get("spend") or 0), reverse=True)
    return result


def serialize_boost_profile(profile, integration=None):
    if not profile:
        return {
            "provider": "",
            "external_ad_id": "",
            "objective": "",
            "start_date": "",
            "end_date": "",
            "budget": None,
            "currency": "",
            "target_metric": "",
            "target_value": None,
            "manual_status": "",
            "manual_status_set_at": "",
            "api_effective_status": "",
            "api_status_checked_at": "",
            "tracking_ended": 0,
            "last_synced_at": "",
            "sync_error": "",
            "integration_connected": bool(integration and _get(integration, "access_token")),
        }
    payload = {key: _get(profile, key) for key in (
        "id", "org_id", "task_id", "provider", "external_ad_id", "objective",
        "start_date", "end_date", "budget", "currency", "target_metric",
        "target_value", "manual_status", "manual_status_set_at",
        "api_effective_status", "api_status_checked_at", "tracking_ended",
        "last_synced_at", "sync_error", "created_at", "updated_at",
    )}
    payload["budget"] = _to_float(payload.get("budget"))
    payload["target_value"] = _to_float(payload.get("target_value"))
    payload["tracking_ended"] = 1 if payload.get("tracking_ended") else 0
    payload["integration_connected"] = bool(integration and _get(integration, "access_token"))
    return payload


def serialize_image(row):
    return {
        "id": _get(row, "id"),
        "task_id": _get(row, "task_id"),
        "performance_entry_id": _get(row, "performance_entry_id"),
        "original_filename": _get(row, "original_filename") or "",
        "mime_type": _get(row, "mime_type") or "",
        "file_size": _get(row, "file_size") or 0,
        "caption": _get(row, "caption") or "",
        "include_in_report": 1 if _get(row, "include_in_report") else 0,
        "uploaded_at": _get(row, "uploaded_at") or "",
        "view_url": f"/api/performance-images/{_get(row, 'id')}/view",
    }


def determine_status(profile):
    if not profile:
        return {"label": "Not set", "tone": "muted", "active": False, "source": "none", "detail": ""}
    api_status = str(_get(profile, "api_effective_status") or "").strip().upper()
    if _get(profile, "tracking_ended"):
        return {
            "label": "Tracking ended",
            "tone": "muted",
            "active": False,
            "source": "manual",
            "detail": "Manual tracking stop",
        }
    if api_status:
        label, tone = API_EFFECTIVE_STATUS_LABELS.get(api_status, (api_status.replace("_", " ").title(), "muted"))
        return {
            "label": label,
            "tone": tone,
            "active": api_status in ("ACTIVE", "PENDING_REVIEW"),
            "source": "api",
            "detail": f"Meta effective status: {api_status}",
        }
    manual = str(_get(profile, "manual_status") or "").strip().lower()
    if manual in MANUAL_STATUS_LABELS:
        label, tone = MANUAL_STATUS_LABELS[manual]
        active = manual == "active"
        end_date = str(_get(profile, "end_date") or "")
        if active and end_date and end_date < date.today().isoformat():
            label, tone, active = "Ended (window passed)", "muted", False
        return {
            "label": label,
            "tone": tone,
            "active": active,
            "source": "manual",
            "detail": "Manual boost status",
        }
    return {"label": "Not set", "tone": "muted", "active": False, "source": "none", "detail": ""}


def compute_targets(totals, profile):
    if not profile:
        return []
    targets = []
    budget = _to_float(_get(profile, "budget"))
    if budget and budget > 0:
        spent = float(totals.get("spend") or 0)
        pct = round((spent / budget) * 100, 1)
        targets.append({
            "key": "budget",
            "label": "Budget spent",
            "value": spent,
            "target": budget,
            "pct": pct,
            "bar_pct": max(0.0, min(100.0, pct)),
            "display": f"{format_money(spent, totals.get('currency') or _get(profile, 'currency'))} of {format_money(budget, totals.get('currency') or _get(profile, 'currency'))}",
            "kind": "currency",
        })
    target_metric = str(_get(profile, "target_metric") or "").strip()
    target_value = _to_float(_get(profile, "target_value"))
    if target_metric and target_value and target_value > 0:
        value = float(totals.get(target_metric) or 0)
        pct = round((value / target_value) * 100, 1)
        label = target_metric.replace("_", " ").title()
        if target_metric in ("spend", "revenue"):
            display = f"{format_money(value, totals.get('currency') or _get(profile, 'currency'))} of {format_money(target_value, totals.get('currency') or _get(profile, 'currency'))}"
        else:
            display = f"{format_number(value)} of {format_number(target_value)}"
        targets.append({
            "key": target_metric,
            "label": f"Target: {label}",
            "value": value,
            "target": target_value,
            "pct": pct,
            "bar_pct": max(0.0, min(100.0, pct)),
            "display": display,
            "kind": "currency" if target_metric in ("spend", "revenue") else "number",
        })
    start_date = str(_get(profile, "start_date") or "")
    end_date = str(_get(profile, "end_date") or "")
    if start_date and end_date:
        try:
            start_d = date.fromisoformat(start_date)
            end_d = date.fromisoformat(end_date)
            if end_d >= start_d:
                total_days = (end_d - start_d).days + 1
                today = date.today()
                if today < start_d:
                    elapsed = 0
                elif today > end_d:
                    elapsed = total_days
                else:
                    elapsed = (today - start_d).days + 1
                pct = round((elapsed / total_days) * 100, 1) if total_days else None
                targets.append({
                    "key": "window",
                    "label": "Boost window elapsed",
                    "value": elapsed,
                    "target": total_days,
                    "pct": pct,
                    "bar_pct": max(0.0, min(100.0, pct or 0)),
                    "display": f"{elapsed} of {total_days} days",
                    "kind": "days",
                })
        except ValueError:
            pass
    return targets


def _build_observations(totals, timeline, increments, placements, status, profile):
    observations = []
    if not any(totals.get(field) for field in METRIC_FIELDS):
        return ["No performance data has been recorded for this content yet."]
    reach = totals.get("reach") or 0
    impressions = totals.get("impressions") or 0
    if reach or impressions:
        observations.append(
            f"Delivered {format_number(impressions)} impressions and reached {format_number(reach)} people."
        )
    if impressions and totals.get("clicks"):
        ctr = totals.get("ctr")
        observations.append(
            f"Click-through rate is {format_pct(ctr)} ({format_number(totals.get('clicks'))} clicks)."
        )
    if totals.get("engagements"):
        parts = []
        for key, label in (("reactions", "reactions"), ("comments", "comments"), ("shares", "shares"), ("saves", "saves")):
            if totals.get(key):
                parts.append(f"{format_number(totals.get(key))} {label}")
        detail = f" ({', '.join(parts)})" if parts else ""
        rate = totals.get("engagement_rate")
        rate_text = f", engagement rate {format_pct(rate)}" if rate is not None else ""
        observations.append(f"Recorded {format_number(totals.get('engagements'))} engagements{detail}{rate_text}.")
    if totals.get("messages_started") or totals.get("whatsapp_conversations"):
        bits = []
        if totals.get("messages_started"):
            bits.append(f"{format_number(totals.get('messages_started'))} message conversation(s) started")
        if totals.get("whatsapp_conversations"):
            bits.append(f"{format_number(totals.get('whatsapp_conversations'))} WhatsApp conversation(s)")
        observations.append("Messaging activity: " + "; ".join(bits) + ".")
    if totals.get("spend"):
        currency = totals.get("currency") or _get(profile, "currency") or ""
        spend_text = format_money(totals.get("spend"), currency)
        cpr = totals.get("cost_per_result")
        if cpr:
            observations.append(
                f"Spend of {spend_text} produced {format_number(totals.get('conversions') or totals.get('leads'))} results at {format_money(cpr, currency)} per result."
            )
        else:
            observations.append(f"Spend recorded: {spend_text}.")
    if increments:
        best = max(
            increments,
            key=lambda row: (
                int(row.get("clicks") or 0) + int(row.get("engagements") or 0),
                int(row.get("impressions") or 0),
                float(row.get("spend") or 0),
            ),
        )
        if any(best.get(field) for field in ("clicks", "engagements", "impressions", "spend")):
            observations.append(
                f"Strongest recorded period was {best.get('date') or 'the latest entry'} "
                f"({format_number(best.get('impressions') or 0)} impressions, "
                f"{format_number(best.get('clicks') or 0)} clicks, "
                f"{format_number(best.get('engagements') or 0)} engagements)."
            )
    if placements:
        top = placements[0]
        if top.get("impressions") or top.get("spend"):
            observations.append(
                f"{top['name']} was the largest placement ({format_number(top.get('impressions') or 0)} impressions, "
                f"{format_money(top.get('spend') or 0, totals.get('currency') or _get(profile, 'currency') or '')} spend)."
            )
    if status.get("source") == "api" and status.get("detail"):
        observations.append(f"Boost status comes from Meta ({status.get('detail')}).")
    return observations[:7]


def build_performance_snapshot(entries=None, daily_rows=None, profile=None, integration=None):
    entries = entries or []
    daily_rows = daily_rows or []
    manual_sorted = _sort_manual(entries)
    api_sorted = _main_api_rows(daily_rows)
    placements = _placement_rows(daily_rows)
    has_api = len(api_sorted) > 0
    has_manual = len(manual_sorted) > 0
    source = "api" if has_api else ("manual" if has_manual else "none")

    timeline = []
    increments = []
    history = []
    totals = _zero_totals()

    if has_api:
        running = _zero_totals()
        for row in api_sorted:
            day = _api_row_date(row)
            values = _extract_metrics(row)
            _add_totals(running, values)
            point = dict(running)
            point["date"] = day
            point["label"] = day
            timeline.append(point)
            inc = dict(values)
            inc["date"] = day
            inc["label"] = day
            increments.append(inc)
            history.append({
                "date": day,
                "source": "api",
                "notes": _get(row, "notes") or "",
                **values,
            })
        totals = dict(running)
    elif has_manual:
        running = _zero_totals()
        previous = _zero_totals()
        for row in manual_sorted:
            day = _row_date(row)
            values = _extract_metrics(row)
            diff = {}
            for field in METRIC_FIELDS:
                current_val = values.get(field) or 0
                prev_val = previous.get(field) or 0
                delta = current_val - prev_val
                if field in FLOAT_FIELDS:
                    diff[field] = round(delta, 2)
                else:
                    diff[field] = int(delta)
            diff["date"] = day
            diff["label"] = day
            increments.append(diff)
            running = dict(values)
            point = dict(values)
            point["date"] = day
            point["label"] = day
            timeline.append(point)
            history.append({
                "date": day,
                "source": "manual",
                "notes": _get(row, "notes") or "",
                **values,
            })
            previous = dict(values)
        totals = _extract_metrics(manual_sorted[-1])
        history.reverse()

    metrics = derive_metrics(totals)
    status = determine_status(profile)
    targets = compute_targets(metrics, profile)
    observations = _build_observations(metrics, timeline, increments, placements, status, profile)
    actions = [
        {"key": key, "label": label, "value": int(metrics.get(key) or 0)}
        for key, label in ACTION_FIELDS
    ]
    history.sort(key=lambda item: item.get("date") or "", reverse=True)
    return {
        "source": source,
        "has_data": source != "none",
        "has_api_data": has_api,
        "has_manual_data": has_manual,
        "totals": totals,
        "metrics": metrics,
        "timeline": timeline,
        "increments": increments,
        "history": history,
        "placements": placements,
        "actions": actions,
        "status": status,
        "targets": targets,
        "observations": observations,
    }


def current_timestamp():
    return datetime.utcnow().isoformat(timespec="seconds")
