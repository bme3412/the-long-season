# The Long Season: NBA forecast 2026–27

A FiveThirtyEight-style NBA forecast: real ESPN data, two backtested rating models, a 50,000-run Monte Carlo season
simulator with official NBA tiebreakers, play-in and playoff bracket, and an editorial web front end.

```
pipeline/   Python: ingestion, normalization, models, simulation, backtests (uv)
web/        Next.js static site (D3 + SVG) reading web/public/data/*.json
data/       raw payloads, normalized Parquet, fitted models, immutable forecast snapshots
```

```bash
cd pipeline
uv run nbafc update            # ingest → normalize → forecast (both models) → backfill replays → publish
uv run nbafc fit               # refit Elo + Model B + season calibration (~3 min)
uv run pytest -q
cd ../web && npm install && npm run build   # static export in web/out
```

Docs: RESEARCH.md · DATA_SOURCES.md · ARCHITECTURE.md · MODEL_METHODOLOGY.md · DESIGN_SYSTEM.md · IMPLEMENTATION_PLAN.md
