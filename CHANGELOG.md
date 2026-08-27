# Changelog

All notable changes to dox are documented here. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

## [0.1.0] - 2026-08-27

Initial release: agent-speed CLI (`dox new`/`list`/`show`/`search`/`check`/`reindex`) plus a web
dashboard (`dox-web`) for browsing, searching, and editing markdown docs. Five doc types with
per-section hint templates (runbook, architecture-decision, project-summary, retro,
meeting-notes), a soft completeness check that catches an unfilled hint as well as a blank
section, and tix integration (`--epic` auto-fill, an epic-close nudge from tix's own side once it
can see a dox installation).
