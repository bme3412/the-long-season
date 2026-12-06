"""Feature engineering on the normalized games table. Point-in-time safe: every
feature for a game uses only information available before tip-off (schedule-derived
rest is known in advance; nothing here looks at the game's own result)."""
from __future__ import annotations

import polars as pl

from .paths import NORMALIZED


def load_games() -> pl.DataFrame:
    return pl.read_parquet(NORMALIZED / "games.parquet")


def standings_games(games: pl.DataFrame) -> pl.DataFrame:
    """Games that feed ratings: finals of all types plus non-final scheduled games
    with both teams known. Postponed/canceled rows are dropped (a rescheduled game
    appears as its own row)."""
    return games.filter(~pl.col("tbd"), pl.col("status").is_in(["final", "scheduled", "in_progress"]))


def add_rest(games: pl.DataFrame) -> pl.DataFrame:
    """Days since each team's previous game (any season type, same season), capped at 4.
    b2b = played the previous calendar day."""
    g = standings_games(games).with_row_index("_r")
    long = pl.concat([
        g.select("_r", "season", "game_date", team=pl.col("home"), side=pl.lit("h")),
        g.select("_r", "season", "game_date", team=pl.col("away"), side=pl.lit("a")),
    ]).sort("team", "game_date", "_r")
    long = long.with_columns(
        rest=(pl.col("game_date") - pl.col("game_date").shift(1).over("team", "season")).dt.total_days()
    ).with_columns(pl.col("rest").fill_null(4).clip(0, 4))
    h = long.filter(pl.col("side") == "h").select("_r", h_rest="rest")
    a = long.filter(pl.col("side") == "a").select("_r", a_rest="rest")
    return (
        g.join(h, on="_r").join(a, on="_r").sort("_r").drop("_r")
        .with_columns(h_b2b=pl.col("h_rest") == 1, a_b2b=pl.col("a_rest") == 1)
    )
