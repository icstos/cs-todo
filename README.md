# cs-todo

[![Python](https://img.shields.io/badge/Python-3.12%2B-green)](https://python.org)
[![CS UI](https://img.shields.io/badge/UI-cs--ui-blue)](https://github.com/icstos/cs-ui)
[![SQLite](https://img.shields.io/badge/Storage-SQLite-lightgrey)](https://sqlite.org)

A quiet little desktop todo app: today's tasks as one list you can drag into shape, or as a 2×2
urgency-importance board that tells you what to do first. Tick things off, and everything stays in a
local SQLite file.

Written in Python on top of [cs-ui](https://github.com/icstos/cs-ui), with a five-layer MVVM
structure where the UI never touches the database and the business rules never touch a widget.

> 中文说明见 [README_CN.md](README_CN.md)。

## What it does

- **Today's tasks, plus a placeholder** — a left sub-menu switches between «今日任务» and
  «后台任务»; the latter is deliberately an empty page for now.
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
- **Create and edit in a dialog** — the title is required (an empty one is rejected with a gentle
  hint); importance defaults to important, urgency to not urgent (that is the plan quadrant),
  category to work. Coming from a parent, the form opens with a read-only «父任务» row on top.
- **A due date, and when it was created** — pick a due date from the calendar in the dialog. The row
  then reads «逾期 2 天» / «今天截止» / «明天截止» or just the date, in the tone that fits; completed
  tasks stop shouting and simply show the date. Creation time is written automatically and shown
  read-only when you edit a task.
- **Tick to finish** — completed rows go grey with a strikethrough, and the ring in the header shows
  both the percentage and the absolute `done/total`.
- **Drag by the handle** — grab the handle at the start of a row: drop it on a row's **top edge**
  to place it right above, on a row's **body** to make it that row's subtask, on empty space to set
  it free and send it last. In the board you can cross quadrants on the way. Only the handle drags,
  so clicking a button inside a row is never mistaken for a drag.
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
- **cs-ui**, importable as `ui`, in the same environment. It pulls in `flet` and `flet-charts`;
  this project never imports flet directly.
- `sqlmodel` (declared in `pyproject.toml`)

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
| `Esc` | Step back one layer: close the form → close the delete confirm → clear the search |

Shift combinations are left alone on purpose, so the app does not fight a host shell's global
search when it is embedded.

## Where the data lives

One table, `tasks`, mapped by SQLModel: `id`, `title`, `importance`, `urgency`, `category`,
`status`, `labels`, `note`, `due_date`, `sort_order`, `created_at`, `updated_at` — the last two are
timezone-aware UTC. The quadrant takes no column of its own: it is computed from `importance` ×
`urgency`.

`due_date` is a plain calendar date, not a timestamp: "when is this due" is a local-calendar
question, and storing it as a moment would slip a day across time zones. `created_at` is filled in
by the model when a task is first saved; editing a task never touches it and only refreshes
`updated_at`.

`initialize()` is idempotent: it creates the table on first run, and when it opens an older file it
adds the missing `sort_order` / `labels` / `due_date` / `importance` / `urgency` columns. The manual
order is backfilled only when `sort_order` itself is new, so later upgrades keep the arrangement you
dragged into place. A legacy one-dimensional `priority` is converted on the first upgrade
(high → important and urgent, medium → important, low → neither) and then dropped. New tasks land at
the top of the list.

## Project layout

```
cs-todo/
├── main.py                  # thin entry: sys.path bootstrap + run()
├── pyproject.toml           # src layout, `cs-todo` console script
├── scripts/
│   └── check_architecture.py# AST guard for layers and annotations
└── src/cs_todo/
    ├── bootstrap.py         # composition root: the only place that wires classes
    ├── _paths.py            # project root / database / assets paths
    ├── models/              # Task, enums, display labels, frozen state, errors
    ├── infra/               # TaskRepository port + SQLite implementation
    ├── service/             # TaskService port + validation, filtering, stats
    ├── viewmodel/           # pure-Python ViewModel + TodoViewModelImpl
    └── view/                # cs-ui components, design tokens, hooks, formatting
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
python scripts/check_architecture.py
```

This is a static AST pass, no app launch needed. It verifies the one-way dependency graph, that
high layers import only ports, that nothing does a dynamic import, that only `view/` touches `ui`,
and that every function is fully annotated. Currently: **5 layers / 37 modules, all green.**

## Small notes

- The design is light-mode only on purpose — one defined look beats half-finished theming. The brand
  color and window geometry live in `src/cs_todo/view/design.py`.
- «后台任务» is a placeholder page by design: it shows a short explanation and deliberately offers
  no create button, so an empty page never looks broken.
- Display text for importance / urgency / quadrant / category / status lives in
  `src/cs_todo/models/constants.py`; both the pills on screen and the search index read the same
  dictionary, so they cannot drift apart.
- The quadrant colors are not decorative: red (do now), blue (schedule), orange (delegate), grey
  (later). Blue is the brand color rather than a warning tone because "important, not urgent" is
  where long-term value lives.

