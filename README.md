# cs-todo

[![Python](https://img.shields.io/badge/Python-3.12%2B-green)](https://python.org)
[![CS UI](https://img.shields.io/badge/UI-cs--ui-blue)](https://github.com/icstos/cs-ui)
[![SQLite](https://img.shields.io/badge/Storage-SQLite-lightgrey)](https://sqlite.org)

A quiet little desktop todo app: today's tasks as one list you can drag into shape, or as a 2×2
urgency-importance board that tells you what to do first — and a calendar that answers "what happens
on which day". Tick things off, and everything stays in a local SQLite file.

Written in Python on top of [cs-ui](https://github.com/icstos/cs-ui), with a five-layer MVVM
structure where the UI never touches the database and the business rules never touch a widget.

> 中文说明见 [README_CN.md](README_CN.md)。

## What it does

- **Three sections** — the left sub-menu switches between «今日任务», «日历» and «后台任务»:
  two ways to read the same tasks (a list and a month), plus a scheduler centre for background work.
- **Importance × urgency, not a single priority** — two dimensions of two steps each (important or
  not, urgent or not) cross into the Eisenhower quadrants, and each quadrant is named after what you
  should do: **立即做** (do now), **计划做** (schedule), **委托做** (delegate), **稍后做** (later).
  The quadrant is derived from the two fields rather than stored, so it can never contradict them.
  Category, labels and notes live on the same row.
- **List ⇄ quadrant, one click apart** — the switch sits right of the search box, and both views
  share one filtered set: the list is for working down a plan, the board is for seeing what must
  move now. Every quadrant card has its own tinted background and a coloured spine, so the four
  regions read apart at a glance; each card's «+» creates a task right inside it.
- **Drag inside the board** — drop a task on another quadrant to change its importance and urgency,
  drop it on a row to land right above that row, drop it on empty space to append it to that
  quadrant. While dragging, the row you picked leaves an equal-height placeholder (the list never
  jumps), the pointer carries a titled chip in the quadrant's colour, and both the target card and
  the insertion line light up — you know where it will land before you let go.
- **Subtasks, one level deep** — the «↳» at the start of a row creates a task underneath it. A
  parent carries a «1/3» progress chip, and its subtasks sit indented with a «↳» handle. Ticking a
  parent finishes its open subtasks too; deleting a parent takes its subtasks with it (the confirm
  dialog says how many first). A subtask cannot host subtasks — two levels read fine, deeper ones
  stop being legible in a single card.
- **The calendar: month, week or year** — the top left says which stretch you are looking at and
  flips it; the top right switches granularity. All three share one anchor, so flipping a month and
  then switching to weeks never throws you back to today.
  **Month**: the whole content area is one month grid, Monday first, always six weeks. Every cell
  lays that day out as a rough agenda — small chips in time order, **time first, title after,
  background for state** (green for done with a strikethrough, the quadrant colour for open); what
  does not fit collapses into «+N 更多».
  **Lunar dates**: a small lunar label sits next to the day number — the day name (初二 / 廿九) most
  days, the month name on the first of a lunar month (正月 / 冬月 / 腊月), and the festival name
  itself (春节, 元宵, 端午, 中秋, 重阳, 腊八, 除夕 …) in the brand colour. Tooltips and the day
  dialog spell it out («农历冬月初五»). The conversion reads the standard 1900–2100 lunar table
  locally; outside that range the line is simply omitted rather than guessed.
  **Week**: the title reads «2026年12月的第2周» (a week spanning two months belongs to the month of
  its Thursday), seven columns Monday to Sunday, each a day's timeline — one small card per entry
  (time + title), a header line counting what is left and what is done, and today's column tinted.
  **Year**: twelve mini months whose cells darken with the number of tasks that day (normalised
  against the year's peak, so months compare fairly); click a month label to jump there.
  Entries are placed by their anchor: **finished work sits at the moment it was finished**; **open
  work sits on its due time** — a task with an hour and minute lands on that exact time (09:30
  stays 09:30), while a date-only task gets a rough hour by urgency (do-now 09:00, delegate 10:30,
  schedule 14:00, later 16:00), drifting 30 minutes apart inside a slot and steering around exact
  times. Click any chip for the **detail dialog** (quadrant, category, due, created and
  finished times, parent and subtask progress, labels, notes) and tick it complete or jump to edit;
  click «+N 更多» or the empty part of a cell for that day's full hour-by-hour agenda. How many
  chips a cell holds — and how tall a year cell is — comes from the measured size, so shrinking the
  window never clips a task. Tasks with neither a due date nor a finish belong to no day; the header
  says how many.
- **Background tasks that keep watch** — a unified scheduler built on `AsyncIOScheduler` bound to
  the page event loop. Four scenarios: **interval reminders** (every N seconds / minutes / hours),
  **one-shot reminders** (pick an exact date and time), **scheduled scripts** (path + arguments,
  with interval / daily / once rules) and **periodic data refresh** (reloads tasks and calendar
  data). Each row shows live status text, the next run time and a progress bar while running;
  create, delete, pause, resume, run-now, filter by kind and inspect run history on one page.
  Jobs persist in SQLite and are restored on restart; a failing job records the error and raises a
  failure alert without affecting the others. Foreground reminders use cs-ui `Notification` cards,
  while a blurred or minimised window switches to `flet-notifications` desktop notifications.
  Closing the window automatically calls the scheduler `shutdown` and cleans up child processes.
- **Create and edit in a dialog** — the title is required (an empty one is rejected with a gentle
  hint); importance defaults to important, urgency to not urgent (that is the plan quadrant),
  category to work. Coming from a parent, the form opens with a read-only «父任务» row on top.
- **A due time down to the minute, and when it was created** — clicking «截止时间» opens a month
  calendar with a time bar underneath: pick a date (the dialog stays open), set any hour / minute
  from the two dropdowns (defaulting to the next full hour, so picking “today” never starts out
  overdue), then press «完成» to commit; «取消» discards and «清除» clears the due. «定时 / 全天»
  toggles between a date + time (the default for new tasks) and a date-only all-day due (kept as-is
  for legacy rows; switch to 定时 to add a time when editing). The row then reads «逾期 2 小时» /
  «逾期 15 分钟» / «今天 09:30 截止» / «明天 09:30 截止» or «12月20日 09:30», in the tone that
  fits; completed tasks stop shouting and simply show the date (and time). Creation time is written
  automatically and shown read-only when you edit a task.
- **Tick to finish** — completed rows go grey with a strikethrough, and the ring in the header shows
  both the percentage and the absolute `done/total`.
- **Drag by the row's left edge** — the grip at the start of a row is the hint, but the whole
  strip to its left is grabbable, padding included: drop on a row's **top edge** to place it right
  above, on a row's **body** to make it that row's subtask, on empty space to set it free and send
  it last. In the board you can cross quadrants on the way. Only that left strip drags, so clicking
  a button inside a row is never mistaken for a drag.
- **Search that matches what you see** — title, note, labels, and the very category, importance,
  urgency and quadrant words printed on the row, so nothing is visible yet unsearchable.
- **Filters and Focus mode** — filter by category and status; Focus mode narrows things to
  unfinished *important and urgent* work — the first quadrant — and locks the filter controls.
- **Three shortcuts** — `Ctrl+N` new, `Ctrl+F` search, `Esc` steps back one layer at a time.
- **Optimistic updates** — tick / delete / reorder repaint immediately; if the write fails the list
  reloads from the database and a toast explains what happened.
- **One brand color, light theme** — `#2563EB` is the only literal color in the app; cs-ui's palette
  engine expands it into the Material 3 roles. Window opens at 1024×720 (minimum 820×560).

## Requirements

- Python ≥ 3.12
- **cs-ui ≥ 1.2.0**, importable as `ui`, in the same environment (flet 1.2.0 baseline). It pulls in
  `flet` and `flet-charts`; this project never imports flet directly.
- `sqlmodel`, `apscheduler` and `flet-notifications` (declared in `pyproject.toml`; the
  notifications extension should match the flet 1.2 series used by cs-ui)

## Run

```bash
# 1) cs-ui first — the app imports `ui`
pip install -e ../cs-ui        # or, once published: uv pip install cs-ui

# 2) then this project
pip install -e .
python main.py                 # or the console script: cs-todo
```

`main.py` is a deliberately thin entry: it puts `src/` on `sys.path` before importing anything, so a
plain `python main.py` also works without installing — and keeps working after packaging, where the
package tree sits under `<app>/src/` and only `<app>/` is on the path.

The first launch creates `cs_todo.db` in the project root (ignored by git) with an empty task list.
Everything stays local; nothing leaves your machine.

## Keyboard shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+N` | Open the new-task dialog |
| `Ctrl+F` | Focus the search field |
| `Esc` | Step back one layer: close the form → close the delete confirm → close the task detail
  → clear the search |

Shift combinations are left alone on purpose, so the app does not fight a host shell's global
search when it is embedded.

## Where the data lives

One table, `tasks`, mapped by SQLModel: `id`, `title`, `importance`, `urgency`, `category`,
`status`, `labels`, `note`, `due_date`, `due_time`, `parent_id`, `sort_order`, `created_at`,
`updated_at`, `completed_at` — every timestamp is timezone-aware UTC. The quadrant takes no column
of its own: it is computed from `importance` × `urgency`.

`due_date` is a plain calendar date, not a timestamp: "when is this due" is a local-calendar
question, and storing it as a moment would slip a day across time zones. `due_time` is the local
wall-clock time of that day, down to the minute (seconds and microseconds are zeroed on write);
`NULL` means an all-day due that only knows its date. Both fields are local readings and are never
converted across time zones. A `due_time` always has a `due_date` (the service layer keeps that
invariant, so "time without date" cannot be stored). The default time is the next full hour
(after 23:00 it lands on 23:59); the single source of these rules is `models/due.py` and the
wording table lives in `view/formatting.py`, both pure functions that accept an injected "now".
`created_at` is filled in by the model when a task is first saved; editing a task never touches it
and only refreshes `updated_at`. `completed_at` is stamped exactly once, at the moment a task
really becomes done — the calendar needs it to put "this was finished on that day" back where it
belongs; `updated_at` would move the finish date every time you edit a title.

`initialize()` is idempotent: it creates the table on first run, and when it opens an older file it
adds the missing `sort_order` / `labels` / `due_date` / `due_time` / `importance` / `urgency`
columns. When `due_time` is added, every old row stays `NULL` (a date-only all-day due — the same
meaning it had before the upgrade). The manual
order is backfilled only when `sort_order` itself is new, so later upgrades keep the arrangement you
dragged into place. A legacy one-dimensional `priority` is converted on the first upgrade
(high → important and urgent, medium → important, low → neither) and then dropped. New tasks land at
the top of the list.

Two more tables map background work: `background_jobs` holds the name, kind, schedule rule,
paused / finished flags and last result; `background_runs` keeps each execution's time, outcome,
summary and output. One-shot `run_at` and daily times are local wall-clock values (the same
convention as due times). On restart unfinished interval / daily jobs are rescheduled, paused jobs
stay paused, and a one-shot job whose grace period has passed is marked «已错过计划时间».

## Project layout

```
cs-todo/
├── main.py                  # thin entry: sys.path bootstrap + run()
├── AGENTS.md                # project map & guard rails for developers / AI agents
├── pyproject.toml           # src layout, `cs-todo` console script
├── scripts/
│   ├── check_architecture.py# AST guard for layers and annotations
│   ├── test_ui_contract.py  # cs-ui 1.2 contract: versions, public API, deprecated usage
│   ├── test_due_time.py     # due-time rules: pure functions + migration & storage round-trip
│   └── test_background.py   # background jobs: rules, persistence, async schedule & restore
└── src/cs_todo/
    ├── bootstrap.py         # composition root: the only place that wires classes
    ├── _paths.py            # project root / database / assets paths
    ├── models/              # Task, background jobs, enums, quadrants, due rules, agenda, state
    ├── infra/               # repository ports + SQLite stores + APScheduler async adapter
    ├── service/             # task / background ports + validation, filtering, async execution
    ├── viewmodel/           # pure-Python ViewModel + TodoViewModelImpl
    └── view/                # cs-ui components, tokens, hooks, desktop notifications, background page
```

Dependencies only ever point one way:

```
view ──▶ viewmodel ──▶ service ──▶ infra
   ╲          │            │          │
    ╲         ▼            ▼          ▼
     ╲────────────── models ─────────┘
```

Each higher layer knows only the **port** below it (`infra.ports`, `service.ports`,
`viewmodel.ports`), so swapping SQLite or the whole UI is a change in `bootstrap.py` and nowhere
else. The view model holds immutable state and publishes a single callback; the view reads
`vm.view` and never keeps a second copy of the truth.

## Checks

```bash
python scripts/check_architecture.py   # static layering + annotation guard
python scripts/test_ui_contract.py     # cs-ui 1.2 / flet 1.2 contract guard
python scripts/test_due_time.py        # due-time rule table + legacy migration + storage round-trip
python scripts/test_background.py      # background jobs: rules / persistence / async schedule & restore
```

`check_architecture.py` is a static AST pass, no app launch needed. It verifies the one-way
dependency graph, that high layers import only ports, that nothing does a dynamic import, that only
`view/` touches `ui`, and that every function is fully annotated. Currently: **5 layers / 51 modules, all green.**
`test_ui_contract.py` runs 19 assertions: the cs-ui / flet 1.2 version baseline, that every `ui`
name the source touches still exists, that deprecated input-border fields and the old
`dropdownm2` / `DataTable2` entries never come back, plus the `SegmentedButton` set semantics,
hover-payload normalisation, keyboard-enum normalisation, calendar callback and the minimum
`SelectBox` width. `test_due_time.py` runs 53 assertions against a throwaway SQLite file (default
time, minute flooring, the three overdue tiers, wording tables, calendar placement, write contract).
`test_background.py` runs 76 assertions with temporary databases and scripts (rule validation,
script commands, persistence, interval reminders, script success / failure, periodic refresh,
pause / resume, restart restore, failure isolation, shutdown cleanup and view-model events); its
exit code is the verdict and your real data is never touched.

## Small notes

- The design is light-mode only on purpose — one defined look beats half-finished theming. The brand
  color and window geometry live in `src/cs_todo/view/design.py`.
- Background scheduling uses only `AsyncIOScheduler` bound to `page.loop`, so every callback runs
  on the main-thread event loop; scripts always run through `asyncio.create_subprocess_*` and never
  block the UI.
- Display text for importance / urgency / quadrant / category / status lives in
  `src/cs_todo/models/constants.py`; both the pills on screen and the search index read the same
  dictionary, so they cannot drift apart.
- The quadrant colors are not decorative: red (do now), blue (schedule), orange (delegate), grey
  (later). Blue is the brand color rather than a warning tone because "important, not urgent" is
  where long-term value lives.
- Type comes from cs-ui and is never re-declared here: the bundled Alibaba PuHuiTi (with a system
  fallback chain) is applied once through the theme, and every text style cs-ui hands to Flutter
  carries the family with it — a `TextStyle` replaces the inherited one rather than merging, so a
  style that only sets size would silently drop back to the platform font.
- Developers and AI agents: start from [AGENTS.md](AGENTS.md) for the project map, red lines and
  verification flow. The cs-ui 1.2.0 adaptations (set-based segmented selection, hover / keyboard
  normalisation, state-dict input borders, minimum `SelectBox` width) are pinned by
  `scripts/test_ui_contract.py`.


内容由AI生成

---
AIGC:
  Label: "1"
  ContentProducer: 001191340100MA8QP9WJ5400000
  ProduceID: 1e358118-0d52-451c-9201-3653248d66b4:6b5e3e6b-b0d2-4065-b7f1-0fe380ee1d2c
  ReservedCode1: ""
  ContentPropagator: 001191340100MA8QP9WJ5400000
  PropagateID: 1e358118-0d52-451c-9201-3653248d66b4:6b5e3e6b-b0d2-4065-b7f1-0fe380ee1d2c
  ReservedCode2: ""
---
