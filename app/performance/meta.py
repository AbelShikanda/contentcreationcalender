"""Minimal Meta Marketing API client for boosted task performance.

Only reads ad status and ad insights. Tokens are passed per request and never
logged or returned in error messages.
"""
from __future__ import annotations

import json
import os
from urllib.parse import urlparse

import requests

DEFAULT_TIMEOUT = 30
DEFAULT_VERSION = os.environ.get("META_GRAPH_VERSION", "v23.0")

INSIGHT_FIELDS = (
    "impressions",
    "reach",
    "spend",
    "clicks",
    "inline_link_clicks",
    "ctr",
    "cpc",
    "cpm",
    "actions",
    "action_values",
    "date_start",
    "date_stop",
)

ACTION_PRIORITY = {
    "reactions": (
        "post_reaction",
        "onsite_conversion.post_reaction",
        "like",
    ),
    "comments": (
        "comment",
        "onsite_conversion.comment",
    ),
    "shares": (
        "share",
        "post_share",
    ),
    "saves": (
        "post_save",
        "onsite_conversion.post_save",
        "save",
    ),
    "video_views": (
        "video_view",
        "onsite_conversion.video_view",
    ),
    "messages_started": (
        "onsite_conversion.messaging_conversation_started_7d",
        "onsite_conversion.messaging_first_reply",
        "onsite_conversion.total_messaging_connection",
        "onsite_conversion.messaging_user_depth_2_message_send",
    ),
    "leads": (
        "lead",
        "onsite_conversion.lead_grouped",
        "leadgen_grouped",
        "onsite_conversion.lead",
    ),
    "conversions": (
        "purchase",
        "omni_purchase",
        "onsite_conversion.purchase",
        "offsite_conversion.fb_pixel_purchase",
        "complete_registration",
    ),
    "engagements": (
        "post_engagement",
    ),
    "link_clicks": (
        "link_click",
        "onsite_conversion.link_click",
    ),
}

REVENUE_ACTIONS = (
    "purchase",
    "omni_purchase",
    "onsite_conversion.purchase",
    "offsite_conversion.fb_pixel_purchase",
)


class MetaError(Exception):
    def __init__(self, message, status=None, code=None):
        super().__init__(message)
        self.status = status
        self.code = code


def _base_url():
    override = os.environ.get("META_GRAPH_BASE_URL")
    if override:
        return override.rstrip("/")
    version = os.environ.get("META_GRAPH_VERSION", DEFAULT_VERSION).strip("/")
    return f"https://graph.facebook.com/{version}"


def normalize_account_id(account_id):
    value = str(account_id or "").strip()
    if not value:
        return ""
    return value if value.startswith("act_") else f"act_{value}"


def _to_float(value):
    try:
        return float(value) if value not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


def _to_int(value):
    try:
        return int(round(float(value))) if value not in (None, "") else 0
    except (TypeError, ValueError):
        return 0


def _request(path, token, params=None, timeout=DEFAULT_TIMEOUT):
    if not token:
        raise MetaError("Meta access token is not configured")
    if not path:
        raise MetaError("Meta ad account or ad id is missing")
    url = path if path.startswith("http") else _base_url() + "/" + path.lstrip("/")
    query = dict(params or {})
    query["access_token"] = token
    try:
        response = requests.get(url, params=query, timeout=timeout)
    except requests.RequestException as exc:
        raise MetaError(f"Meta request failed: {exc}") from exc
    try:
        payload = response.json()
    except ValueError as exc:
        raise MetaError(f"Meta returned an invalid response (HTTP {response.status_code})") from exc
    if response.status_code >= 400 or (isinstance(payload, dict) and payload.get("error")):
        error = payload.get("error") if isinstance(payload, dict) else {}
        message = ""
        code = None
        if isinstance(error, dict):
            message = error.get("message") or ""
            code = error.get("code")
        if not message:
            message = f"Meta returned HTTP {response.status_code}"
        hint = ""
        if code in (190, 102):
            hint = " The Meta access token is invalid or expired."
        elif code in (17, 4, 32, 613):
            hint = " Meta rate limit reached; try again later."
        elif code == 100:
            hint = " Check the ad ID and account permissions."
        raise MetaError(message + hint, status=response.status_code, code=code)
    return payload


def _paged(path, token, params=None, max_pages=5):
    rows = []
    next_url = None
    current_params = dict(params or {})
    for page in range(max_pages):
        if page == 0:
            payload = _request(path, token, current_params)
        else:
            payload = _request(next_url, token, None)
        rows.extend(payload.get("data") or [])
        paging = payload.get("paging") or {}
        next_url = paging.get("next")
        if not next_url:
            break
    return rows


def test_connection(account_id, token):
    account = normalize_account_id(account_id)
    if not account:
        raise MetaError("Meta ad account ID is required")
    payload = _request(
        account,
        token,
        {"fields": "id,name,currency,account_status"},
        timeout=20,
    )
    return {
        "id": payload.get("id") or account,
        "name": payload.get("name") or "",
        "currency": payload.get("currency") or "",
        "account_status": payload.get("account_status"),
    }


def fetch_ad_status(ad_id, token):
    ad_id = str(ad_id or "").strip()
    if not ad_id:
        raise MetaError("Meta ad ID is required for status sync")
    payload = _request(
        ad_id,
        token,
        {"fields": "id,name,status,effective_status,start_time,stop_time,created_time"},
        timeout=20,
    )
    return {
        "id": payload.get("id") or ad_id,
        "name": payload.get("name") or "",
        "status": payload.get("status") or "",
        "effective_status": payload.get("effective_status") or "",
        "start_time": payload.get("start_time") or "",
        "stop_time": payload.get("stop_time") or "",
        "created_time": payload.get("created_time") or "",
    }


def _index_actions(rows):
    result = {}
    for item in rows or []:
        if not isinstance(item, dict):
            continue
        action_type = str(item.get("action_type") or "").strip()
        if not action_type:
            continue
        result[action_type] = _to_float(item.get("value"))
    return result


def _first_action(actions, keys):
    for key in keys:
        if key in actions:
            return actions[key]
    return 0.0


def _placement_name(row):
    publisher = str(row.get("publisher_platform") or "").strip()
    position = str(row.get("platform_position") or "").strip()
    if publisher and position:
        return f"{publisher} / {position}"
    return publisher or position


def _parse_insight_row(row, placement=""):
    actions = _index_actions(row.get("actions"))
    values = _index_actions(row.get("action_values"))
    metrics = {}
    for key, aliases in ACTION_PRIORITY.items():
        metrics[key] = _to_int(_first_action(actions, aliases))
    inline_link_clicks = _to_int(row.get("inline_link_clicks"))
    if inline_link_clicks:
        metrics["link_clicks"] = inline_link_clicks
    revenue = _first_action(values, REVENUE_ACTIONS)
    return {
        "metric_date": str(row.get("date_start") or row.get("date_stop") or "")[:10],
        "placement": placement,
        "spend": round(_to_float(row.get("spend")), 2),
        "impressions": _to_int(row.get("impressions")),
        "reach": _to_int(row.get("reach")),
        "clicks": _to_int(row.get("clicks")),
        "link_clicks": metrics.get("link_clicks", 0),
        "reactions": metrics.get("reactions", 0),
        "comments": metrics.get("comments", 0),
        "shares": metrics.get("shares", 0),
        "saves": metrics.get("saves", 0),
        "video_views": metrics.get("video_views", 0),
        "messages_started": metrics.get("messages_started", 0),
        "whatsapp_conversations": metrics.get("whatsapp_conversations", 0),
        "leads": metrics.get("leads", 0),
        "conversions": metrics.get("conversions", 0),
        "revenue": round(revenue, 2),
        "engagements": metrics.get("engagements", 0),
    }


def _fetch_raw_insights(ad_id, token, since=None, until=None, breakdowns=None):
    ad_id = str(ad_id or "").strip()
    if not ad_id:
        raise MetaError("Meta ad ID is required for insights sync")
    params = {
        "fields": ",".join(INSIGHT_FIELDS),
        "level": "ad",
        "time_increment": 1,
        "limit": 500,
    }
    if since and until:
        params["time_range"] = json.dumps({"since": since, "until": until})
    elif since:
        params["time_range"] = json.dumps({"since": since})
    if breakdowns:
        params["breakdowns"] = breakdowns
    return _paged(f"{ad_id}/insights", token, params)


def fetch_ad_insights(ad_id, token, since=None, until=None):
    rows = _fetch_raw_insights(ad_id, token, since=since, until=until)
    parsed = []
    for row in rows:
        normalized = _parse_insight_row(row)
        if not normalized["metric_date"]:
            continue
        parsed.append(normalized)
    return parsed


def fetch_placement_insights(ad_id, token, since=None, until=None):
    rows = _fetch_raw_insights(
        ad_id,
        token,
        since=since,
        until=until,
        breakdowns="publisher_platform,platform_position",
    )
    parsed = []
    for row in rows:
        placement = _placement_name(row)
        if not placement:
            continue
        normalized = _parse_insight_row(row, placement=placement)
        if not normalized["metric_date"]:
            continue
        parsed.append(normalized)
    return parsed


def is_valid_facebook_url(url):
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        return False
    return host == "graph.facebook.com" or host.endswith(".facebook.com")
