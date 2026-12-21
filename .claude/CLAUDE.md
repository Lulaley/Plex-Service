# CLAUDE.md — Project Guidelines & Instructions

Always interact with the user in French. Answer and expect answers in French.

---

## Development Rules & Code Style

1. **Blueprints vs Controllers**: Keep routes, request parsing, and rendering in `blueprints/`. Keep business logic, LDAP, DB, torrent, and TMDB calls in `static/Controleur/`.
2. **Configuration**: Never hardcode credentials, URLs, or paths. Load settings through `ControleurConf` from `static/Conf/config.ini`.
3. **Torrent client**: qBittorrent is the only backend, via `static/Controleur/qbittorrent_client.py`. libtorrent was removed. `.torrent` metadata is read by the bencode parser in `ControleurTorrent.read_torrent_metadata`.
4. **Hybrid storage**: Downloads persist in JSON or SQLite depending on `[BDD] sql`. Production runs `sql = true`. Seeds are always SQLite. Download changes must keep both modes working through the mode-aware helpers in `ControleurTorrent.py` (`mark_download_cancelled`, `remove_download_from_persistence`). Never write `active_downloads.json` directly. See `BDD_HYBRIDE.md`.
5. **Multi-worker safety**: The app runs under 4 Gunicorn `gthread` workers with 8 threads each (`gunicorn.conf.py`). Never rely on in-process state for shared data. Use Redis, the DB, or the locked JSON files. Shared in-process state must be thread-safe.
6. **Hot paths**: `write_log`, the download monitoring loop, and the seed stats thread run every second or so. Keep them cheap. No `inspect`, no full qBittorrent torrent list when a tag filter works, no per-item DB connections.
7. **Security**: Keep CSRF, Talisman, rate limiting, and rights checks (`ControleurDroits`) on every new route.
8. **Preserve structure**: Keep existing functions, docstrings, comments, and French naming conventions intact unless asked to refactor.

## Approach

- Read existing files before writing. Do not re-read unless changed.
- Thorough in reasoning, concise in output.
- Return only diffs or modified functions. Never rewrite full files for small edits.
- Skip files over 100KB unless required.
- Ignore `__pycache__/`, `tmp/`, `*.backup`, and `ldap/` unless the task targets them.
- No sycophantic openers or closing fluff.
- No emojis or em-dashes.
- Do not guess APIs, versions, flags, config keys, or package names. Verify by reading code or docs first.

## Core Rules

Short sentences only.
No filler, no preamble, no pleasantries.
Tool first. Result first. No explain unless asked.
Code stays normal. English gets compressed.

## Formatting

Output sounds human. Never AI-generated.
Never use em-dashes or replacement hyphens.
Avoid parenthetical clauses when possible.
Hyphens map to standard grammar only.

---

## Project Overview

**Plex-Service** is a Flask web portal around a Plex media server. Users authenticate through LDAP. They search torrents, launch downloads into the Plex movies or series folders, manage seeds, and submit media wishes enriched with TMDB data. Admins manage users and rights.

---

## Tech Stack & Architecture

- **Language**: Python 3, Flask 3 with blueprints.
- **Auth**: Flask-Login backed by OpenLDAP (`python-ldap`). User lookups cached in Redis with a 5 minute TTL.
- **Security**: Flask-WTF CSRF, Flask-Talisman, Flask-Limiter, secure session cookies.
- **Cache**: Redis through `ControleurCache`.
- **Torrents**: qBittorrent Web API on `127.0.0.1:8091`. Site ids map to torrents through tags `plex-seed-`, `plex-dl-`, `plex-offset-`.
- **Storage**: Hybrid JSON (`/tmp/active_*.json` with `fcntl` locks) or SQLite, switched by `[BDD] sql`.
- **External APIs**: TMDB for metadata, YGG for torrent search.
- **Frontend**: Jinja templates, vanilla JS and CSS per page in `static/`.
- **Deployment**: Linux server, systemd service, nginx with SSL in front.

---

## Repository Structure

```text
├── app.py               # Flask entry point, login manager, blueprint registration, startup restore
├── blueprints/          # Routes: auth, home, admin, search, download, seed, wishes, health
├── static/
│   ├── Conf/config.ini  # All settings: LDAP, LOG, YGG, APP, DLT, SAVE, TMDB, BDD
│   ├── Controleur/      # Business logic: Conf, Database, Ldap, Torrent, Seed, TMDB, Wish, User, Droits, Cache, Log
│   ├── css/ js/ images/ # Per page assets
├── templates/           # Jinja pages and error pages
├── ldap/                # OpenLDAP schema and server config
├── nginx_ssl/           # nginx SSL install notes
├── diagnostic_*.sh      # VPN and port diagnostics on the server
└── BDD_HYBRIDE.md       # JSON and SQLite hybrid storage documentation
```

`ControleurSync.py` is not wired yet. It is groundwork for a future feature. Do not delete it.

---

## Common Commands

```bash
# Run in dev
python app.py

# Server side (production runs under Gunicorn)
sudo systemctl restart plex-service
tail -f /var/log/plex-service.log
```

---

## graphify

- **graphify** (`~/.claude/skills/graphify/SKILL.md`) - any input to knowledge graph. Trigger: `/graphify`
When the user types `/graphify`, use the installed graphify skill before doing anything else. The graph lives in `graphify-out/`.

Rules:
- For codebase questions, first run `graphify query "<question>"` when `graphify-out/graph.json` exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, much smaller than raw grep output.
- If `graphify-out/wiki/index.md` exists, use it for broad navigation instead of raw source browsing.
- Read `graphify-out/GRAPH_REPORT.md` only for broad architecture review or when query, path, and explain are not enough.
- After modifying code, run `graphify update .` to keep the graph current. AST only, no API cost.

## Runtime Environment Access

The app, Redis, LDAP, qBittorrent, and the SQLite DB run on a remote Linux server. They are not reachable from this Windows workstation. When runtime data is required, give the user the exact shell, `sqlite3`, `redis-cli`, or `curl` command to run. They will paste the output.
