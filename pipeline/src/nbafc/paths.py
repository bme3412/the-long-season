from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data"
RAW = DATA / "raw"
NORMALIZED = DATA / "normalized"
FORECASTS = DATA / "forecasts"
REFERENCE = DATA / "reference"
WEB_DATA = ROOT / "web" / "public" / "data"
LOGS = DATA / "logs"
