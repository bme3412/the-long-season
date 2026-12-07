import json

from nbafc import cli


def _run(root, model, run_id, ts, replay=False):
    d = root / model / run_id
    d.mkdir(parents=True)
    name = "players.json" if model == "players" else "forecast.json"
    (d / name).write_text(json.dumps({"run": {"forecast_ts": ts, "replay": replay}}))
    return d


def test_prune_keeps_newest_live_run_per_day_and_all_replays(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "FORECASTS", tmp_path)
    early = _run(tmp_path, "elo", "2026-12-07T0210Z__a__c", "2026-12-07T02:10:00+00:00")
    late = _run(tmp_path, "elo", "2026-12-07T0540Z__b__c", "2026-12-07T05:40:00+00:00")
    other_day = _run(tmp_path, "elo", "2026-12-06T2220Z__c__c", "2026-12-06T22:20:00+00:00")
    replay = _run(tmp_path, "elo", "2026-12-06__d__c", "2026-12-07T05:41:00+00:00", replay=True)
    p_old = _run(tmp_path, "players", "2026-12-07__e__x", "2026-12-07T02:12:00+00:00")
    p_new = _run(tmp_path, "players", "2026-12-07__f__x", "2026-12-07T05:42:00+00:00")
    assert cli.prune_live_runs() == 2
    assert not early.exists() and not p_old.exists()
    assert late.exists() and other_day.exists() and replay.exists() and p_new.exists()
