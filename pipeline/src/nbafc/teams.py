"""Canonical franchise table. One row per franchise; ESPN abbreviations normalized
to the NBA's official three-letter codes. Conferences/divisions are for 2026-27 and
have been unchanged since 2004-05 (the period we backtest on)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Team:
    abbr: str        # canonical (NBA official) code
    espn_abbr: str
    espn_id: str
    name: str        # e.g. "Celtics"
    location: str    # e.g. "Boston"
    conference: str  # "E" | "W"
    division: str
    color: str       # primary hex, used sparingly in UI


TEAMS: list[Team] = [
    Team("ATL", "ATL", "1", "Hawks", "Atlanta", "E", "Southeast", "#C8102E"),
    Team("BOS", "BOS", "2", "Celtics", "Boston", "E", "Atlantic", "#007A33"),
    Team("BKN", "BKN", "17", "Nets", "Brooklyn", "E", "Atlantic", "#000000"),
    Team("CHA", "CHA", "30", "Hornets", "Charlotte", "E", "Southeast", "#1D1160"),
    Team("CHI", "CHI", "4", "Bulls", "Chicago", "E", "Central", "#CE1141"),
    Team("CLE", "CLE", "5", "Cavaliers", "Cleveland", "E", "Central", "#860038"),
    Team("DAL", "DAL", "6", "Mavericks", "Dallas", "W", "Southwest", "#00538C"),
    Team("DEN", "DEN", "7", "Nuggets", "Denver", "W", "Northwest", "#0E2240"),
    Team("DET", "DET", "8", "Pistons", "Detroit", "E", "Central", "#C8102E"),
    Team("GSW", "GS", "9", "Warriors", "Golden State", "W", "Pacific", "#1D428A"),
    Team("HOU", "HOU", "10", "Rockets", "Houston", "W", "Southwest", "#CE1141"),
    Team("IND", "IND", "11", "Pacers", "Indiana", "E", "Central", "#002D62"),
    Team("LAC", "LAC", "12", "Clippers", "LA", "W", "Pacific", "#C8102E"),
    Team("LAL", "LAL", "13", "Lakers", "Los Angeles", "W", "Pacific", "#552583"),
    Team("MEM", "MEM", "29", "Grizzlies", "Memphis", "W", "Southwest", "#5D76A9"),
    Team("MIA", "MIA", "14", "Heat", "Miami", "E", "Southeast", "#98002E"),
    Team("MIL", "MIL", "15", "Bucks", "Milwaukee", "E", "Central", "#00471B"),
    Team("MIN", "MIN", "16", "Timberwolves", "Minnesota", "W", "Northwest", "#0C2340"),
    Team("NOP", "NO", "3", "Pelicans", "New Orleans", "W", "Southwest", "#0C2340"),
    Team("NYK", "NY", "18", "Knicks", "New York", "E", "Atlantic", "#006BB6"),
    Team("OKC", "OKC", "25", "Thunder", "Oklahoma City", "W", "Northwest", "#007AC1"),
    Team("ORL", "ORL", "19", "Magic", "Orlando", "E", "Southeast", "#0077C0"),
    Team("PHI", "PHI", "20", "76ers", "Philadelphia", "E", "Atlantic", "#006BB6"),
    Team("PHX", "PHX", "21", "Suns", "Phoenix", "W", "Pacific", "#1D1160"),
    Team("POR", "POR", "22", "Trail Blazers", "Portland", "W", "Northwest", "#E03A3E"),
    Team("SAC", "SAC", "23", "Kings", "Sacramento", "W", "Pacific", "#5A2D81"),
    Team("SAS", "SA", "24", "Spurs", "San Antonio", "W", "Southwest", "#2F3B45"),
    Team("TOR", "TOR", "28", "Raptors", "Toronto", "E", "Atlantic", "#CE1141"),
    Team("UTA", "UTAH", "26", "Jazz", "Utah", "W", "Northwest", "#002B5C"),
    Team("WAS", "WSH", "27", "Wizards", "Washington", "E", "Southeast", "#002B5C"),
]

assert len(TEAMS) == 30
BY_ABBR = {t.abbr: t for t in TEAMS}
BY_ESPN_ID = {t.espn_id: t for t in TEAMS}
ABBRS = [t.abbr for t in TEAMS]           # index order used by all arrays
INDEX = {a: i for i, a in enumerate(ABBRS)}
