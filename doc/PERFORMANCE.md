# Task performance & client reports

The performance workspace tracks post and boost results **per calendar task**. It
supports manual check-ins and optional Meta Ads API sync, and turns either source
into a client-ready report with PDF and Excel exports.

## Where to find it

Open a task in the calendar/day/scheduler drawer and choose the **Performance** tab.
Past tasks remain editable in this tab because boosts usually report after publishing.

## Manual entries

The **Log performance update** form saves a cumulative snapshot:

- date, spend, impressions, reach, clicks, link clicks
- likes/reactions, comments, shares, saves, video views
- messages started and optional **WhatsApp conversations**
- leads, conversions, revenue, notes

Multiple snapshots create a progress timeline; the latest snapshot is the headline
total. Engagements are calculated as likes + comments + shares + saves. All manual
values are labeled self-reported and are never summed with API data.

## Boost setup and status

Set objective, start/end dates, budget, currency, target metric/value and a manual
status (`active` / `paused` / `ended`). If a Meta ad ID is linked and an integration
is configured:

- Meta `effective_status` overrides the manual status (`ACTIVE`, `PAUSED`,
  `ARCHIVED`, `COMPLETED`, `PENDING_REVIEW`, etc.).
- **Sync now** fetches ad status, daily insights and placement breakdowns.
- Opening a task/report auto-syncs when the last sync is older than 30 minutes.
- After a boost ends, daily syncs continue for up to 7 days to capture late
  attribution, then stop.
- **End tracking** stops API sync immediately for that task.

## Meta Ads API setup

1. Create a Meta app and a long-lived system-user or Graph API token with `ads_read`.
2. Find the ad account ID (`act_...`) that owns the boosted post.
3. In **Settings → Integrations → Meta Ads performance**, save the account ID and
   token, choose currency, then **Test connection**.
4. In a task's Performance tab, paste the boosted **Meta ad ID** and save.

The token is stored encrypted and is never returned by API responses or exports.
The connector uses `https://graph.facebook.com/<version>`; override the version or
base URL with `META_GRAPH_VERSION` or `META_GRAPH_BASE_URL`.

## Client report and exports

From the Performance tab open:

- **Client report** — branded HTML report (`/org/<id>/task/<task_id>/report`)
- **PDF** — server-rendered with WeasyPrint (`.../report.pdf`)
- **Excel** — multi-sheet workbook with embedded images and native charts
  (`.../report.xlsx`)

Report contents: executive summary, KPI tiles, target progress, cumulative line
chart, daily bar chart, engagement/messaging and placement breakdown bars, history
table, observations, creative context and attached images.

## Images

Upload PNG/JPEG/WebP images in the Performance tab (up to 8 MB each). Images are
validated/normalized with Pillow, stored under `uploads/performance/<org>/<task>/`,
served through an org-checked route, and included in the HTML/PDF/Excel report.
Each image has an **Include in report** toggle (default on) and a caption.

## Data semantics

- API-synced figures come from Meta Ads insights; manual entries are self-reported.
- API data is primary when present; manual snapshots remain visible in history.
- Reach is not summed across placements; placement breakdown rows are separate.
- Message and WhatsApp figures are conversation starts, not inbox contents.

## Tests

```bash
pytest -q test_content_calendar.py
```

Covers schema, manual snapshots, org isolation, report HTML/PDF/Excel, image
validation/toggling, Meta status/insights/error handling, and org Metrics integration.
