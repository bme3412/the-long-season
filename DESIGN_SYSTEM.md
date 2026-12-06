# Design system

The publication is called **The Long Season**. It's an independent statistical desk, not a dashboard. The forecast table
is the interface; everything else hangs off a row.

## Three directions (all built on live data at `/directions`)

| | A. Statistical newspaper | B. Living league table | C. Forecast laboratory |
|---|---|---|---|
| Organizing idea | The probability matrix *is* the page. Dense rows, shaded cells, small multiples below | Rank is position. Teams are lines moving through dates, and the table is the last column of a bump chart | Every number is a distribution. Teams are shown as the shape of their 50,000 outcomes |
| Primary encoding | Cell shade = probability | Vertical position = projected wins over time; line weight = playoff odds | Histogram of final wins with 80% band; seed probability strip |
| Reading mode | Scan and compare across columns | Watch change: who rose, who fell | Explore uncertainty: how wide is the range? |
| Strength | Highest information density; closest to the 538 tradition | Makes movement legible at a glance | Honest about uncertainty; resists false precision |
| Weakness | Movement only via a delta toggle | Hard to read exact probabilities; crowded mid-table | Slow to scan; poor for "who's the favorite" |

**Decision:** ship **A as the spine**, borrowing **B's movement** (delta mode: every probability cell can show change vs. 1, 7 or 30 days
ago, or opening night, plus a championship-race line chart) and **C's distributions** (each team drill-down leads with its
win histogram and seed strip). This keeps the matrix scannable while every row can open into uncertainty and history.

## Typography

| Role | Face | Notes |
|---|---|---|
| Headlines, dek, body prose | **Source Serif 4** (variable optical size) | Headline 40/44 at 600; dek 19/28 at 400 italic for standfirsts |
| Column heads, labels, controls | **IBM Plex Sans Condensed** 500–600, uppercase, +0.06em tracking, 11px | Condensed so 11 columns fit at 1,100px |
| Numbers | Plex Sans Condensed with `font-variant-numeric: tabular-nums` | Right-aligned; every probability cell carries its `%` sign |

## Color

```
paper        #FAF8F3   warm white page
ink          #191817   text
ink-2        #5B5853   secondary text
rule         #E4DFD5   hairlines (1px), table row rules
rule-strong  #1A1917   2px rule under masthead and table head
prob ramp    #FAF8F3 → #D7E3EA → #8FB3C9 → #3F7397 → #163F5E   (steel blue; perceptually even in OKLCH)
champ ramp   #FAF8F3 → #F4D9C6 → #E39C72 → #C35A2C → #7F2E10   (burnt orange; champion column only)
up           #1F6E4A ▲    down  #A63A1E ▼   (always paired with an arrow glyph, never color alone)
east / west  small caps label "E" / "W" in ink-2, no team-color fills
```

Team colors appear only as a 3px tick beside the logo and as the line color when a team is highlighted in a chart. Text over a
cell flips to paper color above 55% of the ramp, so contrast stays ≥ 4.5:1.

## Probability cells

* Shade = `ramp(p^0.6)`. The power curve spends more of the ramp on the 1–30% range where most teams live.
* Labels: `<1%` and `>99%` instead of 0 and 100. Simulated 0 or 1 still shows `<1%`/`>99%`: a forecast that never happened in 50,000 runs is not a mathematical elimination, and v1 does not compute clinching.
* The championship column is the hottest ramp and the widest cell, but uses the same type size. Hierarchy comes from color, not size.
* Delta mode: the cell shade still shows the current probability, and the label becomes `▲4` / `▼11`, colored by direction.

## Layout and chrome

* Single centered column, max 1,180px; table can bleed to 1,280px. No sidebars, cards, shadows or gradients.
* Masthead: publication name, a 2px rule, then headline and dek with a freshness line ("Updated Dec 5, 9:32 p.m. ET · data
  through Dec 4 · 50,000 simulations").
* Controls sit in one row of text-like segmented buttons above the table (East / West / All · Elo / Adjusted · date ·
  compare). They're underlined when active, not boxed.
* Sticky table head and sticky team column. On mobile (<720px) the table shows team, record, projection, playoffs and title by default;
  the rest scrolls horizontally behind the sticky team column.

## Charts

* D3 for scales, shapes and axes; rendered as SVG in React.
* Direct labels at line ends instead of legends. Gridlines are 1px `rule`, and axes have no domain line.
* Hover: crosshair plus a values list ordered by value. Tooltips are plain paper boxes with a 1px ink border.
* Motion: 150ms opacity and position transitions only, disabled under `prefers-reduced-motion`.
