# Content Calendar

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
- **Metrics** — track output and workflow progress.
- **LLM-assisted drafting** — generate and refine content packages with configurable providers.

## Showcase

The `site/` directory contains the static showcase deployed to GitHub Pages. Any
push to `main` triggers `.github/workflows/pages.yml`, which republishes the site
automatically.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 app.py
```

Then open http://127.0.0.1:5050 (default port).

## Documentation

Guides live in [`doc/`](doc/):

- [Content Strategy](doc/CONTENT_STRATEGY.md)
- [Calendar System](doc/CALENDAR_SYSTEM.md)
- [Daily Cadence](doc/DAILY_CADENCE.md)
- [Platforms](doc/PLATFORMS.md)
- [Repurposing Matrix](doc/REPURPOSING_MATRIX.md)
- [Style Guide](doc/STYLE_GUIDE.md)
- [LLM Setup](doc/LLM_SETUP.md)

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
