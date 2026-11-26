# SitingDash — Ohio Pilot

Static site for the Ohio data-center siting pilot (Licking, Delaware, Franklin and Union counties), fed by SitingIntel's research export.
Live via GitHub Pages at `https://winecoolermike.github.io/sitingdash/` (changes go live only when pushed, and pushes need Jeff's OK).

- Overview: `/` (both county risk scores, how the score works, downloads)
- County pages: `/licking-oh/`, `/delaware-oh/`, `/franklin-oh/`, `/union-oh/` (every record in plain HTML tables; row `id` = record id).
  Old `/#licking-oh` and `/#delaware-oh` links redirect to them.

## Build (local only; Pages serves the committed output)

```bash
cd /workspace/sitingdash
tools/sync-data.sh                 # copy SitingIntel's export, rebuild overlay, regenerate pages
# or, if data/ohio-pilot.json is already current:
python3 tools/build-overrides.py && python3 tools/build.py
python3 -m http.server 8765 --bind 127.0.0.1   # preview at http://127.0.0.1:8765/
```

## Data and labels

- `data/ohio-pilot.json` (Licking, Delaware) and `data/ohio-phase2.json` (Franklin, Union) — SitingIntel exports, copied unmodified (schema 0.2.0).
- `data/sitingdash-overrides.json` — SitingDash overlay v2 (only what the feed doesn't already cover; see SCHEMA.md).
- `data/risk-rubric.json` — risk-score constants (tune and rebuild). `data/risk-scores.json` — generated scores with components.
- `downloads/` — per-county, per-section CSVs and one combined CSV (generated).
- Every record shows ✓ FACT / ≈ INFERENCE / ? UNCONFIRMED (word + icon + border style), its sources, notes (collapsed), and its
  last-verified date. Severity shows ▲▲▲ HIGH / ▲▲ MEDIUM / ▲ LOW / ○ UNRATED and who applied the rubric.
- The risk score is a **SitingDash estimate (inference)**, never a sourced fact. Method: SCHEMA.md "Risk score" and the page's
  "How this score works".

## Design

Default theme "Civic Clarity" (off-white, navy, Inter). Optional muted "Terminal" theme (dark, no effects; neon only on the
monospace logo and numbers). Choice is saved in `localStorage` (`sd-theme`); first visit follows `prefers-color-scheme`.
All text checked at ≥ 4.5:1 contrast in both themes; base text 16px, nothing below 12px; nothing is told apart by color alone.

## Search indexing

Indexable (Jeff's OK, 2026-11-13): `robots: index, follow`, canonical links, Open Graph, schema.org Dataset JSON-LD, and
`sitemap.xml`. No `robots.txt`: crawlers only read it at the host root, which this project repo can't serve.

## Files

```
index.html and <county>/index.html for 4 counties            # generated
css/style.css, js/app.js, favicon.svg
data/ohio-pilot.json, data/ohio-phase2.json, data/sitingdash-overrides.json, data/risk-rubric.json, data/risk-scores.json
downloads/*.csv                                             # generated
tools/build.py, tools/build-overrides.py, tools/sync-data.sh
sitemap.xml, SCHEMA.md, README.md
```

Not legal, financial, or political advice.
