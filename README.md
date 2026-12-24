# Content Calendar

[![Latest release](https://img.shields.io/github/v/release/AbelShikanda/contentcreationcalender)](https://github.com/AbelShikanda/contentcreationcalender/releases)

A content operations dashboard for planning, scheduling, and repurposing content
across every platform. One core idea becomes a full day of platform-native
touchpoints — managed from a single workspace.

![Content Calendar dashboard](site/assets/dashboard.png)

**Live showcase:** https://abelshikanda.github.io/contentcreationcalender/

> The GitHub Pages site is a static showcase of the dashboard screenshots. The
> interactive Flask app runs locally (or on your own server).

## Features

- **Calendar-first planning** — schedule content by day, week, or month.
- **One idea, many platforms** — repurpose a core idea into native posts.
- **Organizations and context** — separate brands, audiences, and knowledge bases.
- **Ideas workspace** — capture, review, and promote ideas into content.
- **Platform operations** — manage channels, formats, and repurposing rules.
- **Metrics** — track workflow progress plus manual or Meta-synced post performance.
- **Per-task performance reports** — boost tracking, image attachments, client-ready HTML, PDF and Excel reports.
- **LLM-assisted drafting** — generate and refine content packages with configurable providers.

## Showcase

The `site/` directory contains the static showcase deployed to GitHub Pages. Any
push to `main` triggers `.github/workflows/pages.yml`, which republishes the site
automatically.

The same workflow also versions the project from conventional commit messages:

- `fix:` → patch (e.g. `v1.0.1`)
- `feat:` → minor (e.g. `v1.1.0`)
- `BREAKING CHANGE:` / `feat!:` → major (e.g. `v2.0.0`)

Each release is tagged and published as a GitHub release, and the deployed
showcase displays the current version in its header and footer.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 app.py
```

Then open http://127.0.0.1:5050 (default port).

On the desktop, `./launch_content_calendar.sh` starts the server if needed and opens the
dashboard in a standalone app window (pass `--browser` to open a normal browser tab).

## Install as an app

Content Calendar is installable as a PWA. When served from `localhost` or HTTPS:

- Click **Install app** in the top bar (or the install banner) and accept the browser prompt.
- **Desktop Chrome/Edge**: installs an app window and shortcut. If the dialog offers **Create desktop shortcut** or **Pin to taskbar**, tick them; otherwise right-click the installed app on the taskbar/Start menu and choose **Pin to taskbar**.
- **Mobile**: use the browser menu's **Install app** / **Add to Home Screen** (iOS Safari: Share → Add to Home Screen).
- **Firefox/Safari desktop**: the Install app button shows browser-specific manual steps.

Browsers require HTTPS or `localhost` for automatic install prompts. Opening the app from a plain HTTP LAN IP will show manual instructions instead. The service worker caches the app shell for an offline fallback; data still requires the Flask server.

## Updates

Open **Settings → Updates** to see the installed version, check GitHub Releases for a
newer version, and install it only when you click **Update now**. When a newer release
is available, an update pill appears in the top bar and a one-time notification is shown.

Updates preserve `content.db`, `uploads/`, and `.secret_key`. Open **Settings → Updates**
and click **Restart server & app** after installing an update (or whenever new code needs
to be loaded). The app restarts itself and reconnects automatically without closing the
desktop window.

## Documentation

Guides live in [`doc/`](doc/):

- [Content Strategy](doc/CONTENT_STRATEGY.md)
- [Calendar System](doc/CALENDAR_SYSTEM.md)
- [Daily Cadence](doc/DAILY_CADENCE.md)
- [Platforms](doc/PLATFORMS.md)
- [Repurposing Matrix](doc/REPURPOSING_MATRIX.md)
- [Style Guide](doc/STYLE_GUIDE.md)
- [LLM Setup](doc/LLM_SETUP.md)
- [Task Performance & Reports](doc/PERFORMANCE.md)

## Project structure

```
app.py                      Flask application and API
app/content_engine/         Content generation engine
templates/                  Jinja page templates
static/                     CSS and JavaScript
doc/                        Markdown guides
site/                       Static GitHub Pages showcase
.github/workflows/pages.yml Pages deployment workflow
```
