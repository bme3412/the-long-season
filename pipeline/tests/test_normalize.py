import copy

import polars as pl
import pytest

from nbafc.normalize import NormalizationError, parse_event, validate

EV = {
    "id": "1", "date": "2026-12-05T00:00Z", "season": {"year": 2027, "type": 2},
    "competitions": [{
        "type": {"abbreviation": "STD"}, "neutralSite": False, "notes": [],
        "status": {"type": {"name": "STATUS_FINAL"}},
        "competitors": [
            {"homeAway": "home", "team": {"id": "1"}, "score": "107", "statistics": []},
            {"homeAway": "away", "team": {"id": "20"}, "score": "98", "statistics": []},
        ],
    }],
}


def test_parse_maps_espn_ids_and_et_date():
    r = parse_event(EV)
    assert (r["home"], r["away"], r["home_score"]) == ("ATL", "PHI", 107)
    assert str(r["game_date"]) == "2026-12-04"  # 7pm ET on Dec 4


def test_cup_final_and_allstar_excluded():
    ev = copy.deepcopy(EV); ev["competitions"][0]["type"]["abbreviation"] = "CC"
    assert parse_event(ev) is None
    ev = copy.deepcopy(EV); ev["competitions"][0]["competitors"][0]["team"]["id"] = "31"
    assert parse_event(ev) is None


def test_unknown_status_fails_loudly():
    ev = copy.deepcopy(EV); ev["competitions"][0]["status"]["type"]["name"] = "STATUS_WEIRD"
    with pytest.raises(NormalizationError):
        parse_event(ev)


def test_tbd_final_rejected():
    ev = copy.deepcopy(EV); ev["competitions"][0]["competitors"][0]["team"]["id"] = "-1"
    with pytest.raises(NormalizationError):
        parse_event(ev)


def test_duplicate_ids_rejected():
    r = parse_event(EV)
    df = pl.DataFrame([r, r])
    with pytest.raises(NormalizationError):
        validate(df)
