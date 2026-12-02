Name: Train details panel: current position and schedule
Created: 2026-12-02
Revised: 2026-12-02
Status: awaiting user testing

## Abstract

A double click on a train's row on the dashboard's train board (any column except PF) opens a details panel in place of the queue sidebar, and the queue is hidden while the panel is shown. The panel shows the train's current position, taken from the etrain.info running status page, and its route as a narrow timeline: arrival times on the left, the route line with a dot per station, the station name with its platform, and departure times on the right. The stations the train runs through without halting are folded under "Show N stations" and expand on a click. A train icon on the route line marks the position, placed proportionally inside a folded gap when the train is between halting stations. The panel does not name its data source. The console gains a matching command, so both frontends keep parity.

## Motivation

1. The board shows only this station's times. An operator cannot see where a late train is now, or how its delay has developed along the route, without leaving IRAS.
2. etrainlib already has `get_running_status` and `get_train_schedule`, but nothing uses the running status, and its parser does not return the train's position.

### etrain.info findings (from running status pages saved on 2026-12-01)

Samples: 12441 (running, between halts), 15028 started 30 November (halted at Hatia, `CANCEL` cells), 15028 started 29 November (reached destination), 15027 (not started), 12034, 12872, 15301, 16203, 16620 (fully cancelled).

1. The current position is marked by a `div.vtrain` (holding `i.icon-train`) inside the row's `td.vline` cell. While the train runs the div also has the class `vtrainrun`; once it has reached its destination the class is absent. Not-started and fully cancelled trains have no marker.
2. The marked row can be a halting station (`tr.odd` / `tr.even`) or a no-halt station (`tr.itmd`). For 12441 the marker sat on SHIVAJI BRIDGE, a no-halt row, one row before NEW DELHI.
3. The route line is coloured per row: `vline-ug vline-dg` / `vcircle-g` behind the train, `vline-uy vline-dy` / `vcircle-y` ahead of it, and `vline-ug vline-dy` on the marked row.
4. Each row's "kms to go" is measured from the train's current position: negative behind it, 0 at the marker and positive ahead. Before the train starts, it is measured from the source (15027: Sarla Road 7 kms, Sason 14 kms).
5. The banner (`td.hodd`) summarises the state, for example "Train is running late by 2:50 Hours when it arrived SHIVAJI BRIDGE (CSB) at 13:17 01-Dec-2026.", "Train has not started yet.", "Train has reached destination SAMBALPUR JN (SBP) at 17:18 30-Nov-2026." or "Train is FULLY CANCELLED from … to …."
6. The time column is headed "Actual/Expected". Each cell is a time and date followed by a bracket: a delay such as `(-2:50h)`, `(RT)`, or `(ETA)` on a station ahead. The sign convention of the delay bracket has not been confirmed.
7. Halting rows are numbered like the schedule's `index`. Their text carries the station name but no station code.
8. No-halt rows are listed along the whole route, behind and ahead of the train (15028: 181 no-halt rows, 47 of them ahead of the train). They sit in route order between the halting rows, are numbered `--`, are hidden by default (`hide` class), and are counted on the next visible row as "+ N No Halt Stations" (15027: three before Rengali, three between Rengali and Jharsuguda Jn). Each has a name and "kms to go" only; only the marked no-halt row has a time (12441: 13:17 at Shivaji Bridge).
9. A page may be served from a cache ("This is an old data & it was Updated N minutes ago"). The Refresh link's `live` attribute adds `new=1`.
10. `get_running_status` needs the train's source station code (`atstn`) and its start date. The live board's train-name link carries both (`live="train=<no>&atstn=<source>&date=<dd-mm-yyyy>&final=1"`); `_parse_larrdep_data` discards them today.

### Gaps in the current etrainlib running status parser

1. It reads only `tr.odd` / `tr.even`, so no-halt stations and a position on a no-halt row are lost.
2. It returns neither the banner, the position marker, the "kms to go", nor whether a time is actual or expected.
3. It passes `CANCEL`, `CANCELLED` and `DIVERTED` cells to `strptime` and fails (the 15028 Hatia sample has a `CANCEL` cell).
4. It labels the shown time `tt_arr` / `tt_dept`, although the column is the actual or expected time.

## Design Goals

1. Show the current position and the full halting schedule for any train on the board, from the dashboard and the console.
2. Keep etrainlib limited to requesting and parsing (new parsing goes into `etrainlib/parser.py`); merging the schedule with the running status lives outside etrainlib.
3. Send every request through `Engine.etrain_lock`, so a captcha is asked once, and fetch each train's schedule once per session.
4. Leave the board, the queue and announcing unaffected while the panel is open.
5. Use icons from `gui/icons.py`, never unicode glyphs.
6. Match the existing code style (plain functions and dicts, `self.log`, short domain abbreviations).

## Implementation Plan

### Data each flow needs

Opening the panel:
1. The train number and name, and its source station code and journey start date, from the board row.

Schedule (`get_train_schedule`, fetched once per train):
1. Per halting station: index, code, name, distance, platform, scheduled arrival, scheduled departure, and the day number of each.

Running status (`get_running_status`, fetched per D2):
1. The banner text and the cache age text when present.
2. Per halting station, matched to the schedule by index: the actual or expected arrival and departure, the delay bracket, whether each time is actual or expected, the cell kind (time, `CANCEL`, `CANCELLED`, `DIVERTED`), the platform and the "kms to go".
3. Per gap between two halting stations: its no-halt stations in route order, each with its name and "kms to go", and the actual time of the marked one.
4. The position: the marked row (a halting index, or a gap and the no-halt station in it) and whether the train is running or has reached its destination.

Position inside a gap (D3): the fraction is the distance the train has covered from the previous halting station over the distance between the two halting stations, from the "kms to go" of those two rows: `-kms_prev / (kms_next - kms_prev)`.

Panel state:
1. The train the panel shows, whether the queue was shown before the panel replaced it, which gaps are expanded, and whether a request is in flight.

### Step 1: etrainlib parsing

Files: `etrainlib/parser.py`.

1. `_parse_larrdep_data` also returns the source station code and start date from the train-name link's `live` attribute.
2. The running status parser also returns the banner, the cache age text, the position (findings 1 and 2), the no-halt rows (finding 8), and per row the "kms to go"; per halting row also the cell kind and whether the time is actual or expected. `CANCEL`, `CANCELLED` and `DIVERTED` cells no longer reach `strptime`.

Steps 3.1 and 3.2 of the scheduled plan `announcements/service-changes` need the same parsing; it is done here once and reused there.

### Step 2: Engine

Files: `iras/engine.py`.

1. `via_stations` keeps the schedule it already fetches, per train, alongside `via_codes`, so the panel does not fetch it again. `set_station` clears it with `via_codes`.
2. A new async command `train_details(train_no)` takes the source code and start date from `self.live`, fetches the schedule when it is not kept, fetches the running status, both under `etrain_lock`, and returns the merged result: the halting stations with scheduled and actual or expected times, the gaps with their no-halt stations, the position with its fraction inside a gap, and the banner.
3. It returns None, and logs why, when the train has left the board or a request fails.

### Step 3: Dashboard

Files: `gui/dashboard.py`, `gui/icons.py`.

1. The right side of the splitter becomes a `QStackedWidget` holding the queue card and a new details card.
2. A double click on a board row opens the train (D1): `cellDoubleClicked` on any column except `PF_COLUMN` shows the details card in place of the queue, and shows the queue toggle as off. The PF column keeps its edit trigger.
3. Details card header: train number and name, a refresh button (`fetch` icon) and a close button (new `close` icon). Below it, the banner text.
4. The route is a timeline (Step 5).
5. Refreshes (D2): the refresh button, and the engine's `fetching` event turning False while the panel is open. A refresh is skipped while a request for the panel is still in flight.
6. A spinner shows while the first load runs (the existing `Spinner`); a failure shows its reason in the card.
7. Close, or turning the queue toggle on, brings the queue card back.

### Step 4: Console

Files: `console.py`.

1. `info <no>` prints the banner, the position and the halting stations with their times through `Engine.train_details`, and is listed in `help`. A position on a no-halt station is printed as a line between the two halting stations, naming the no-halt station.

### Step 5: Timeline layout (revision after the design review on 2026-12-02)

Files: `gui/dashboard.py`, `iras/engine.py`, `console.py`.

The first implementation drew the route as an eight-column table with a header (Station, PF, Sch. arr, Arr, Sch. dep, Dep, Delay), which left station names a few letters wide and read as a table. It is replaced by a timeline in the manner of Google's train schedule card, narrower:

```
               │  DAY 1 · 2 DEC
               ●  Hazrat Nizamuddin            05:20
               │  PF 8                         05:22 +2m
               │  ⌄ Show 19 stations
  11:30        ●  Virangana Lakshmibai Jhansi  11:38
  11:34 +4m    │  PF 3                         11:52 +14m
               ◉ (white train on an accent circle)
```

1. Columns: arrival, route line, station, departure. No header row, no grid, taller rows. The arrival and departure cells and the station cell are two-line cells drawn by item delegates; how the scheduled time and the delay appear follows D5.
2. The station cell shows the station name on the first line and "PF n" small and muted on the second. Halting stations use the same display names as the dashboard title (`station_name` from `gui/stations.py`, looked up by code); stations without a code use the etrain.info name in title case.
3. The first station on each date of the run carries a small muted label above its name ("DAY 2 · 3 DEC"), as in the reference card, replacing the "(Day 2)" suffix. The date is that of the station's scheduled arrival, or its scheduled departure where it starts.
4. Time cells (D5): the scheduled time on the first line in muted text; the actual or expected time on the second line, red when late and green when early or on time, followed by the delay ("+5m", "-2m", "+2h 50m") when it is not zero. A cell with `CANCEL`, `CANCELLED` or `DIVERTED` shows "Cancelled" or "Diverted" in red on the second line. The arrival at the source and the departure at the destination are left empty.
5. The fold row reads "Show N stations" when folded and "Hide N stations" when unfolded, beside the `closed` / `open` chevron. Clicking it folds or unfolds the gap, as before.
6. The train marker (D6): the Material Symbols train (D4) in white on an accent-filled circle, with a thin ring in the card colour so the line does not run into it.
7. Nothing in the panel names etrain.info: the "etrain.info updated it …" line is removed, `merge_details` stops passing `age`, and the fallback for an empty page reads "No running status for this train". The console's `info` drops the same line. The banner sentence stays, because it does not name the source.
8. The sidebar width while the details card is shown drops from 580 px to 400 px.

### Verification

1. Run the extended parsers against the 2026-12-01 samples: 12441 (position on a no-halt row), 15028 at Hatia (`CANCEL` cell, halted, no-halt rows ahead), 15028 reached destination (marker without `vtrainrun`), 15027 (not started, no marker), 12034 (fully cancelled).
2. Run the app at a busy station, open a running train, a not-started train and a train that starts at the station; compare the panel with the etrain.info page, expand the gap holding the train, and confirm that the icon moves to the marked no-halt station.
3. Run `info <no>` in the console for the same trains.
4. For Step 5: render the panel offscreen with the saved samples in light and dark themes and check that full station names fit at 400 px, that the day labels appear where the date changes, that late and early times take their colours and signs, and that the marker stands apart from the line.

## Decisions

- **D1** (resolved 2026-12-02): A double click on a train's board row opens the details panel in place of the queue, on any column except PF; a double click on PF keeps editing the platform, and a single click only selects, as today. (Resolves Q1: What opens the details panel?) (recorded by agent)
- **D2** (resolved 2026-12-02): The running status is fetched when the panel opens, again with every board fetch (every `FETCH_EVERY` seconds) while the panel stays open, and on demand from a refresh button in the panel. (Resolves Q2: When is the running status fetched while the panel is open?) (recorded by agent)
- **D3** (resolved 2026-12-02): All stations are listed, including no-halt stations, but the no-halt stations between two halting stations are collapsed into a gap by default. When the train is between two halting stations, the train icon is drawn in that gap at the fraction of the distance it has covered from the previous halting station. Clicking a gap expands it to show its no-halt stations. (Resolves Q3: How is a position on a no-halt station shown?) (recorded by agent)
- **D4** (resolved 2026-12-02): The train icon on the route line is the filled `train` icon from Google's Material Symbols (Apache License 2.0), bundled as `assets/icons/train.svg` with the licence text in `assets/icons/LICENSE`, used on every system and tinted in the accent colour. (recorded by agent)
- **D5** (resolved 2026-12-02): Each arrival and departure shows two lines, as in the Google schedule card shown during the design review on 2026-12-02: the scheduled time on top in muted text, and the actual or expected time below it, coloured red when late and green when early, followed by the delay in minutes as "+5m" (late) or "-2m" (early). (Resolves Q4: How do the scheduled time and the delay appear in the timeline?) (recorded by agent)
- **D6** (resolved 2026-12-02): A white train on an accent-filled circle, in the manner of Google's marker with the colours swapped. Stands out the most. The circle has the colour of the travelled part of the line. (Resolves Q5: How does the train marker stand apart from the route line?)

## Considerations

### Choices made by the author (subject to veto)

| Choice | Where it lives |
| --- | --- |
| The merge of schedule and running status lives in the engine's `train_details`, not in a separate adapter module, because the engine already calls etrainlib directly for the board and the schedule | `iras/engine.py` |
| Scheduled times come from the schedule; actual and expected times come from the running status; rows are matched by halting index | `iras/engine.py` |
| The gap fraction is by distance ("kms to go"), not by time | `iras/engine.py` |
| The cached running status page is accepted (no `new=1`); its age is not shown | `etrainlib`, `gui/dashboard.py` |
| The timeline keeps the `QTableWidget` underneath (no header, no grid, delegates for the two-line cells), so the folding, hidden rows and scroll-to-train code stay as they are | `gui/dashboard.py` |
| The sidebar is 400 px wide while the details card is shown; it returns to 340 px with the queue | `gui/dashboard.py` |
| Expected times (not run yet) stay in italics; the date and whether a time is actual or expected stay in the tooltip | `gui/dashboard.py` |
| The day label sits above the station name inside the station cell, as in the reference card, instead of on a row of its own; its date is the scheduled date (start date plus the schedule's day number) | `gui/dashboard.py` |
| Late and early colours are added to both themes in `gui/theme.py` as `late` and `early`, using Apple's system red and green (light `#D70015` / `#248A3D`, dark `#FF6961` / `#30D158`) | `gui/theme.py` |
| A time exactly on schedule is green with no delay text | `gui/dashboard.py` |
| Delays of an hour or more read "+2h 50m"; under an hour, "+13m" | `iras/timing.py` |
| A no-halt station shows its name on one muted line; the one where the train is shows its actual time on the arrival side | `gui/dashboard.py` |
| `_parse_running_status_data` returns a dict (`banner`, `age`, `stations`) instead of a list; nothing in the repository called it before. The parser keeps `age`; the engine no longer passes it on | `etrainlib/parser.py`, `iras/engine.py` |
| A double click on the play column does not open the panel; its button takes the click | `gui/dashboard.py` |
| Every gap is collapsible, not only the one holding the train; expanded gaps stay expanded across refreshes of the same train | `gui/dashboard.py` |
| A gap row is 24 px high, so the icon's place inside it is coarse | `gui/dashboard.py` |
| The route colours come from the palette in `gui/theme.py` | `gui/dashboard.py` |
| When the shown train leaves the board, the panel keeps its last data until closed; a refresh then reports that the train is no longer on the board | `gui/dashboard.py` |
| Changing station closes the panel and brings the queue back | `gui/dashboard.py` |
| Opening a different train while the panel is open replaces its contents | `gui/dashboard.py` |
| The console lists halting stations only, with no gaps to expand, and keeps "(Day 2)" after scheduled times | `console.py` |
| New icon `close`: SF Symbol `xmark`, Qt theme icon `WindowClose` | `gui/icons.py` |
| New icon `train` from a file (D4); `gui/icons.py` gains `ICON_FILES` for icons drawn from files and `tinted` for a one-colour copy | `gui/icons.py`, `assets/icons/` |

### Other considerations

1. Each running status request may raise an etrain.info captcha. The request shares `etrain_lock` with the board fetch and the build loop, so the panel can wait behind a build in progress. Under D2 the open panel adds one request per fetch cycle.
2. Running status pages are large (about 300 KB for long routes, more than 200 rows). Parsing happens on the event loop as the existing parsers do.
3. The start date is taken from the board link, not derived from the schedule's day numbers, so trains that started on an earlier day need no date arithmetic.
4. Halting rows carry no station code, so codes come from the schedule. No-halt stations are shown by name only.
5. Checked on 2026-12-02 with PySide6 6.12.0: the SF Symbols `xmark` and `train.side.front.car` resolve on this Mac, and `QIcon.ThemeIcon.WindowClose` exists. The train icon comes from a file instead (D4).
6. `parsedatetime` is no longer imported anywhere, because the old running status helpers that used it were removed. It is still listed in `pyproject.toml`.
7. Long display names ("Virangana Lakshmibai Jhansi") may still be cut short at 400 px; the full name stays in the tooltip.

## User Feedback

### Design review 2026-12-02

1. Double clicking a train should show its current position and its schedule with arrival and departure times.
2. The details should be shown in place of the queue, and the queue hidden when a train is clicked on the train list.
3. All intermediate stations are listed but collapsed by default; the train icon is positioned x% of the way after the previous station, and clicking the gap shows all the intermediate stations.
4. The plan was approved with "proceed"; the train icon should come from Material Icons or a similar set.
5. The panel must not mention etrain.info (no "etrain.info updated it …" line); the person using it does not need to know where the data comes from.
6. The train icon needs space around it on the route line, or a colour different from the line.
7. The schedule should not look like a table. It should be a timeline like Google's train schedule card (arrival on the left, the route line with dots, the station, departure on the right, "Hide N stops" to fold stations), but much narrower.
8. Times follow the Google schedule card: the scheduled time on top, the actual or expected time below in red (late) or green (early), with the delay added as "+5m" or "-2m".

## Open Questions

None.

## Results

### Implemented (2026-12-02)

| Step | Files | What changed |
| --- | --- | --- |
| 1. etrainlib parsing | `etrainlib/parser.py` | `_parse_larrdep_data` adds `start_stn` and `start_date` from the train-name link. `_parse_running_status_data` rewritten: returns `banner`, `age` and every route row (halting and no-halt) with index, name, kms to go, platform, passed, here, running and arrival and departure cells (`time`, `source`, `destination`, `cancel`, `cancelled`, `diverted`, `none`; times carry whether they are actual or expected). The old helpers that passed `CANCEL` cells to `strptime` were removed. |
| 2. Engine | `iras/engine.py` | `schedules` cache and `train_schedule`, shared with `via_stations`; `train_details(train_no)`; module functions `sch_time`, `minutes_late`, `merge_details` (halts with scheduled and actual or expected times, gaps of no-halt stations, position fraction by distance). `merge_details` does not pass `age` on. |
| 3. Dashboard | `gui/dashboard.py`, `gui/icons.py`, `assets/icons/` | Sidebar is a stack of the queue card and a details card. Double click on a board row except PF and play opens it (D1). Refresh button, refresh after every board fetch, skipped while one is in flight (D2). New `close` icon and file-based `train` icon (D4). |
| 4. Console | `console.py`, `iras/timing.py` | `info <train>` prints the banner, the halts and a `>>` line for the position; text helpers `late_text`, `sch_text`, `rs_text`, `short_delay` in `iras/timing.py`. No line names the data source. |
| 5. Timeline (revision) | `gui/dashboard.py`, `gui/theme.py`, `iras/timing.py` | Four headerless columns (arrival, route line, station, departure) at 400 px. `LinesDelegate` draws the multi-line cells from each item's UserRole; `time_lines` builds the scheduled time (muted) over the actual or expected time in `late` red or `early` green with `short_delay` ("+13m", "-23m", "+2h 50m") (D5). Station cell: a "DAY 2 · 1 DEC" label on the first halt of each date, the display name from `station_name` by code (title case otherwise), and "PF n". The fold row reads "Show / Hide N stations" and grows to 60 px when the train is inside it, so its fraction has room. Marker: the train in `accent_text` (white for usual accents) on an accent circle with a 3 px ring in the card colour (D6). The age line and every mention of etrain.info were removed; a failure or "Not on the board any more" shows in a note under the banner. `late` and `early` colours added to both themes. |

### Verification

1. The new parsers were run against the 2026-12-01 samples: 12441 (position on the no-halt row Shivaji Bridge), 15028 started 30 November (at Hatia, `CANCEL` cells), 15028 started 29 November (reached destination), 15027 (not started, `CANCEL` stretch), and 12034, 12872, 15301, 16203, 16620 (fully cancelled). All parsed without errors. All 97 rows of the saved NDLS board carry a source station and start date.
2. `merge_details` on 12441 places the train at 0.997 of the gap before New Delhi; with a test schedule, the delay at New Delhi comes out as 170 minutes, matching the banner's 2:50.
3. The timeline was rendered offscreen with the saved NDLS board and running status pages and a test schedule shifted from the real times, in the light palette and with the dark palette forced: scheduled times over red "+13m" and green "-23m" times; "DAY 2 · 1 DEC" above Bhopal Jn; the marker clear of the line at Hatia and inside the folded gap before New Delhi; with that gap unfolded, the marker on Shivaji Bridge with its 13:17 arrival; stations ahead in hollow grey circles; `CANCEL` cells as red "Cancelled"; Close brings the queue back.
4. `short_delay` gives "", "", "+5m", "-2m", "+59m", "+1h", "+2h 50m", "-1h 15m" for None, 0, 5, -2, 59, 60, 170, -75.
5. Not verified: a live request. The live check on 2026-12-02 stopped at an etrain.info captcha, which a test script does not answer. The first double click in the app is the end-to-end test. The chevron icons on the fold rows come from the system theme and were not visible offscreen.
6. `ruff check` on the changed files reports no errors beyond intentional pairwise `zip` calls; VS Code reports no errors in `gui/dashboard.py`.
