"""日历分区：一张占满内容区的月历，任务直接落在格子里。

每一格就是那一天的**简易日程**：小字任务条按大致时刻从上往下排，时间在前、标题在后，
底色说明状态 —— 绿 = 已完成（并带删除线），象限色 = 待办。于是"这个月长什么样"
和"每天有哪些事"在同一屏里，不必再切到某一天去看。

格子放不下的部分收进「+N 更多」；点它（或点格子空白处）打开那一天的完整日程，
点任一条任务打开详情对话框。两处都能直接勾选完成。

条目的锚点与时刻规则来自 :mod:`cs_todo.models.agenda`：做完的事落在它完成的那一刻，
没做完的落在截止日、配一个按紧急程度分档的大致时刻。视图只负责画，不做判断。
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date

import ui

from cs_todo.models.agenda import (
    WEEKDAY_LABELS,
    AgendaEntry,
    AgendaRow,
    CalendarDay,
    DayCell,
    month_weeks,
)
from cs_todo.models.constants import (
    CATEGORY_LABEL,
    QUADRANT_HINT,
    QUADRANT_LABEL,
    QUADRANT_TRAIT,
)
from cs_todo.models.quadrant import Quadrant
from cs_todo.models.state import CalendarView, TaskDetail
from cs_todo.view.badges import badge
from cs_todo.view.design import (
    CALENDAR_CHIP_ALPHA,
    CALENDAR_CHIP_HOVER_ALPHA,
    CALENDAR_LINE,
    CATEGORY_COLOR,
    QUADRANT_COLOR,
    QUADRANT_FILL,
    QUADRANT_ICON,
    SUCCESS_FILL,
    SUCCESS_TEXT,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)
from cs_todo.view.formatting import (
    format_date_label,
    format_month_title,
    format_timestamp,
    format_weekday,
    is_weekend,
)

__all__ = ["AgendaChip", "CalendarPage", "DayDialog", "MonthGrid", "TaskDetailDialog"]

type DayHandler = Callable[[date], None]
type TaskHandler = Callable[[int], None]

#: 一格里一行任务的高度与行距；小字（caption）压得住，也在鼠标下点得中。
_CHIP_H: int = 18
_CHIP_GAP: int = 2
#: 日期数字那一行的高度（含它与任务行之间的空隙）。
_NUMBER_H: int = 18
def lines_for(row_height: float) -> int:
    """一行能放几行任务：格子先量出真实高度，再决定放几条。

    量出来的值比估算可靠：1024×720 放三行、820×560 放两行，都是量完才算的，
    所以任务条永远不会被裁到一半，也不会留下大片空白。

    Args:
        row_height: 一格的高度（逻辑像素）。

    Returns:
        可容纳的任务行数，夹在 1–6 之间（再少不值得显示，再多也没人看）。
    """
    usable = row_height - _NUMBER_H - 6  # 6 = 格子上下内边距
    lines = int((usable + _CHIP_GAP) // (_CHIP_H + _CHIP_GAP))
    return max(1, min(6, lines))


# --------------------------------------------------------------------------- 小零件
def _card(content: ui.Control) -> ui.Container:
    """日历卡：白底 + 发丝描边 + 大圆角，从浅灰页底上抬起来。"""
    return ui.Container(
        expand=True,
        bgcolor=ui.Colors.SURFACE,
        border=ui.Border.all(1, ui.Colors.OUTLINE_VARIANT),
        border_radius=ui.RADIUS["xl"],
        padding=ui.Padding.all(ui.SPACE["3"]),
        content=content,
    )


def _legend(color: str, label: str) -> ui.Control:
    """图例：一枚 8px 色点 + 一句说明。"""
    return ui.Row(
        spacing=ui.SPACE["1"],
        tight=True,
        vertical_alignment=ui.CrossAxisAlignment.CENTER,
        controls=[
            ui.Container(
                width=8,
                height=8,
                bgcolor=color,
                border_radius=ui.RADIUS["full"],
            ),
            ui.Text(label, size=ui.FONT_SIZE["caption"], color=TEXT_SECONDARY),
        ],
    )


def _accent(entry: AgendaEntry) -> str:
    """条目主色：已完成 = 绿，待办 = 象限色。底色与竖条都从这里取。"""
    return SUCCESS_FILL if entry.is_done else QUADRANT_FILL[entry.task.quadrant.value]


def _entry_tooltip(entry: AgendaEntry) -> str:
    """悬停说明：为什么落在这个时刻。"""
    task = entry.task
    hint = QUADRANT_HINT[task.quadrant.value]
    if entry.is_done:
        return f"{entry.clock} 完成 · {hint}"
    return f"截止 {format_date_label(task.due_date)} · 大致 {entry.clock} · {hint}"


@ui.component
def EntryChip(entry: AgendaEntry, *, on_open: TaskHandler) -> ui.Control:
    """格子里的一条任务：小字「时间 + 标题」，底色说明状态。"""
    hovered, set_hovered = ui.use_state(False)

    accent = _accent(entry)
    alpha = CALENDAR_CHIP_HOVER_ALPHA if hovered else CALENDAR_CHIP_ALPHA
    done = entry.is_done

    return ui.Container(
        height=_CHIP_H,
        bgcolor=ui.Colors.with_opacity(alpha, accent),
        border=ui.Border.only(left=ui.BorderSide(2, accent)),
        border_radius=ui.RADIUS["xs"],
        padding=ui.Padding.only(left=4, right=4),
        alignment=ui.Alignment.CENTER_LEFT,
        tooltip=_entry_tooltip(entry),
        on_click=lambda _: on_open(entry.task.id or 0),
        on_hover=lambda event: set_hovered(str(event.data).lower() == "true"),
        content=ui.Row(
            spacing=4,
            vertical_alignment=ui.CrossAxisAlignment.CENTER,
            controls=[
                ui.Text(
                    entry.clock,
                    size=ui.FONT_SIZE["caption"],
                    weight=ui.FontWeight.W_600,
                    color=accent if done else TEXT_SECONDARY,
                    width=30,
                    max_lines=1,
                    no_wrap=True,
                ),
                ui.Text(
                    entry.task.title,
                    size=ui.FONT_SIZE["caption"],
                    weight=ui.FontWeight.W_500,
                    color=TEXT_MUTED if done else TEXT_PRIMARY,
                    max_lines=1,
                    overflow=ui.TextOverflow.ELLIPSIS,
                    expand=True,
                    style=ui.TextStyle(
                        decoration=(
                            ui.TextDecoration.LINE_THROUGH if done else None
                        )
                    ),
                ),
            ],
        ),
    )


def _more_line(hidden: int, accent: str, on_open: Callable[[], None]) -> ui.Control:
    """「+N 更多」：把它做成一行小字，点它看这一天的全部日程。"""
    return ui.Container(
        height=_CHIP_H,
        padding=ui.Padding.only(left=6),
        alignment=ui.Alignment.CENTER_LEFT,
        on_click=lambda _: on_open(),
        tooltip="查看这一天的全部任务",
        content=ui.Text(
            f"+{hidden} 更多",
            size=ui.FONT_SIZE["caption"],
            weight=ui.FontWeight.W_500,
            color=accent,
            max_lines=1,
            no_wrap=True,
        ),
    )


@ui.component
def _day_cell(
    day: date,
    *,
    cell: DayCell | None,
    today: bool,
    in_month: bool,
    lines: int,
    on_open_day: DayHandler,
    on_open_task: TaskHandler,
    last_in_row: bool,
    last_row: bool,
) -> ui.Control:
    """月历里的一格：日期 + 当天的任务行（或「+N 更多」）。

    整格都是"打开这一天的日程"的点击区；任务条自己要吞掉点击去开详情，
    所以从格子里直接点任务，不必先打开日程。
    """
    hovered, set_hovered = ui.use_state(False)

    number_color = TEXT_PRIMARY if in_month else TEXT_MUTED
    rows: list[ui.Control] = []

    if in_month and cell is not None:
        entries = cell.entries
        hidden = len(entries) - lines
        shown = entries if hidden <= 0 else entries[: lines - 1]
        rows.extend(
            EntryChip(entry, key=f"entry-{entry.task.id}", on_open=on_open_task)
            for entry in shown
        )
        if hidden > 0:
            rows.append(_more_line(hidden, ui.Colors.PRIMARY, lambda: on_open_day(day)))

    hint = f"{day.month}月{day.day}日"
    if cell is not None:
        hint += f" · {cell.total} 项（{cell.pending} 待办 / {cell.done} 已完成）"

    return ui.Container(
        expand=True,
        bgcolor=(
            ui.Colors.with_opacity(0.045, ui.Colors.PRIMARY)
            if today and in_month
            else ui.overlay(0.03)
            if hovered and in_month
            else None
        ),
        border=ui.Border.only(
            right=None if last_in_row else ui.BorderSide(1, CALENDAR_LINE),
            bottom=None if last_row else ui.BorderSide(1, CALENDAR_LINE),
        ),
        padding=ui.Padding.only(left=6, right=6, top=3, bottom=3),
        tooltip=hint,
        on_click=lambda _: on_open_day(day),
        on_hover=lambda event: set_hovered(str(event.data).lower() == "true"),
        content=ui.Column(
            spacing=_CHIP_GAP,
            tight=True,
            horizontal_alignment=ui.CrossAxisAlignment.STRETCH,
            controls=[
                ui.Container(
                    height=_NUMBER_H,
                    alignment=ui.Alignment.CENTER_LEFT,
                    content=ui.Container(
                        width=22,
                        height=22,
                        bgcolor=ui.Colors.with_opacity(0.12, ui.Colors.PRIMARY)
                        if today and in_month
                        else None,
                        border_radius=ui.RADIUS["full"],
                        alignment=ui.Alignment.CENTER,
                        content=ui.Text(
                            str(day.day),
                            size=ui.FONT_SIZE["small"],
                            weight=ui.FontWeight.W_600
                            if today
                            else ui.FontWeight.W_500,
                            color=(
                                ui.Colors.PRIMARY
                                if today and in_month
                                else number_color
                            ),
                        ),
                    ),
                ),
                *rows,
            ],
        ),
    )


@ui.component
def MonthGrid(
    *,
    calendar: CalendarView,
    on_open_day: DayHandler,
    on_open_task: TaskHandler,
) -> ui.Control:
    """6 周 × 7 列的表格：周一开头，固定 6 行（翻月时高度不跳）。

    行与列之间用发丝线分格 —— 一整屏摊下来像一张真正的月历，而不是四十二个浮着的数字。
    "一格放几行任务"取自布局回来的真实高度（``on_size_change``），窗口怎么变都对得上。
    """
    measured, set_measured = ui.use_state(0.0)

    def handle_size(event: ui.LayoutSizeChangeEvent) -> None:
        # 差不到 1px 的抖动不必重渲染：翻来覆去地量会让画面发抖
        if abs(float(event.height) - measured) >= 1:
            set_measured(float(event.height))

    lines = lines_for(measured / 6) if measured else 2
    first = calendar.month
    today = date.today()
    weeks = month_weeks(first)

    rows = [
        ui.Row(
            spacing=0,
            expand=True,
            # 没有 STRETCH，格子只会长到内容那么高：表格竖线断在半空、今天的底色
            # 只铺一条窄带。拉伸之后每一格才真正占满它那一周。
            vertical_alignment=ui.CrossAxisAlignment.STRETCH,
            controls=[
                _day_cell(
                    day,
                    key=f"day-{day.isoformat()}",
                    cell=calendar.cell_of(day),
                    today=day == today,
                    in_month=(day.month == first.month and day.year == first.year),
                    lines=lines,
                    on_open_day=on_open_day,
                    on_open_task=on_open_task,
                    last_in_row=(index == 6),
                    last_row=(row_index == len(weeks) - 1),
                )
                for index, day in enumerate(week)
            ],
        )
        for row_index, week in enumerate(weeks)
    ]

    return ui.Container(
        expand=True,
        on_size_change=handle_size,
        content=ui.Column(spacing=0, expand=True, controls=rows),
    )


# --------------------------------------------------------------------------- 某一天
def _chip_colors(entry: AgendaEntry) -> tuple[str, str]:
    """对话框里的任务条：(实色, 底色)。"""
    accent = _accent(entry)
    return accent, ui.Colors.with_opacity(CALENDAR_CHIP_ALPHA, accent)


@ui.component
def AgendaChip(entry: AgendaEntry, *, on_open: TaskHandler) -> ui.Control:
    """完整形态的任务条（用在"某一天"的对话框里）：时刻 + 标题 + 轻重。"""
    hovered, set_hovered = ui.use_state(False)

    task = entry.task
    accent, tint = _chip_colors(entry)
    if hovered:
        tint = ui.Colors.with_opacity(CALENDAR_CHIP_HOVER_ALPHA, accent)

    overdue = (
        not entry.is_done
        and task.due_date is not None
        and task.due_date < date.today()
    )
    right: list[ui.Control] = []
    if overdue:
        right.append(
            ui.Text(
                "逾期",
                size=ui.FONT_SIZE["caption"],
                weight=ui.FontWeight.W_600,
                color=QUADRANT_COLOR[Quadrant.DO_NOW.value],
            )
        )
    right.append(
        ui.Icon(
            ui.Icons.CHECK_CIRCLE if entry.is_done else QUADRANT_ICON[task.quadrant.value],
            size=ui.ICON_SIZE["md"],
            color=accent,
        )
    )

    return ui.Container(
        height=44,
        bgcolor=tint,
        border=ui.Border.only(left=ui.BorderSide(3, accent)),
        border_radius=ui.RADIUS["md"],
        padding=ui.Padding.symmetric(horizontal=ui.SPACE["3"]),
        alignment=ui.Alignment.CENTER_LEFT,
        tooltip=_entry_tooltip(entry),
        on_click=lambda _: on_open(task.id or 0),
        on_hover=lambda event: set_hovered(str(event.data).lower() == "true"),
        ink=True,
        ink_color=ui.state_layer("hover", role=ui.Colors.ON_SURFACE),
        content=ui.Row(
            spacing=ui.SPACE["2"],
            vertical_alignment=ui.CrossAxisAlignment.CENTER,
            controls=[
                ui.Text(
                    entry.clock,
                    size=ui.FONT_SIZE["caption"],
                    weight=ui.FontWeight.W_600,
                    color=accent if entry.is_done else TEXT_SECONDARY,
                    width=40,
                ),
                ui.Column(
                    spacing=0,
                    tight=True,
                    expand=True,
                    controls=[
                        ui.Text(
                            task.title,
                            size=ui.FONT_SIZE["body"],
                            weight=ui.FontWeight.W_500,
                            color=TEXT_MUTED if entry.is_done else TEXT_PRIMARY,
                            max_lines=1,
                            overflow=ui.TextOverflow.ELLIPSIS,
                            style=ui.TextStyle(
                                decoration=(
                                    ui.TextDecoration.LINE_THROUGH
                                    if entry.is_done
                                    else None
                                )
                            ),
                        ),
                        ui.Text(
                            f"{QUADRANT_LABEL[task.quadrant.value]} · {CATEGORY_LABEL[task.category]}",
                            size=ui.FONT_SIZE["caption"],
                            color=TEXT_SECONDARY,
                            max_lines=1,
                            overflow=ui.TextOverflow.ELLIPSIS,
                        ),
                    ],
                ),
                *right,
            ],
        ),
    )


def _hour_row(row: AgendaRow, *, on_open: TaskHandler) -> ui.Control:
    """时间轴一行：左侧整点、一条发丝基线、右侧任务条。"""
    return ui.Row(
        spacing=ui.SPACE["2"],
        vertical_alignment=ui.CrossAxisAlignment.START,
        controls=[
            ui.Container(
                width=40,
                padding=ui.Padding.only(top=ui.SPACE["1"]),
                alignment=ui.Alignment.TOP_RIGHT,
                content=ui.Text(
                    row.label,
                    size=ui.FONT_SIZE["caption"],
                    color=TEXT_MUTED,
                    weight=ui.FontWeight.W_500,
                ),
            ),
            ui.Container(
                expand=True,
                padding=ui.Padding.only(
                    left=ui.SPACE["3"], top=ui.SPACE["1"], bottom=ui.SPACE["1"]
                ),
                border=ui.Border.only(top=ui.BorderSide(1, CALENDAR_LINE)),
                content=ui.Column(
                    controls=[AgendaChip(entry, on_open=on_open) for entry in row.entries],
                    spacing=ui.SPACE["1"],
                )
                if row.filled
                else ui.Container(height=40),
            ),
        ],
    )


def DayDialog(
    calendar: CalendarView,
    *,
    on_close: Callable[[], None],
    on_open_task: TaskHandler,
) -> ui.AlertDialog:
    """某一天的完整日程：格子放不下的都在这里，点任一条进详情。"""
    day = calendar.day_open or date.today()
    agenda: CalendarDay = calendar.day_agenda or CalendarDay(day, (), 0, 0)

    body: ui.Control = ui.Container(
        width=420,
        height=380,
        content=ui.Column(
            expand=True,
            scroll=ui.ScrollMode.AUTO,
            spacing=0,
            controls=[_hour_row(row, on_open=on_open_task) for row in agenda.rows],
        )
        if not agenda.empty
        else ui.Container(
            expand=True,
            alignment=ui.Alignment.CENTER,
            content=ui.empty_block(
                "这一天没有安排",
                hint="把任务的截止日设在这一天，它就会落进这里",
                icon=ui.Icons.EVENT_NOTE,
            ),
        ),
    )

    return ui.AlertDialog(
        modal=True,
        title=ui.Row(
            spacing=ui.SPACE["2"],
            vertical_alignment=ui.CrossAxisAlignment.CENTER,
            controls=[
                ui.Text(
                    f"{day.month}月{day.day}日",
                    size=ui.FONT_SIZE["title"],
                    weight=ui.FontWeight.W_600,
                    color=TEXT_PRIMARY,
                ),
                ui.Text(
                    format_weekday(day),
                    size=ui.FONT_SIZE["small"],
                    color=(
                        QUADRANT_COLOR[Quadrant.DO_NOW.value]
                        if is_weekend(day)
                        else TEXT_SECONDARY
                    ),
                ),
                ui.Container(expand=True),
                badge(f"{agenda.done} 已完成", SUCCESS_TEXT, icon=ui.Icons.CHECK_CIRCLE),
                badge(f"{agenda.pending} 待办", TEXT_SECONDARY),
            ],
        ),
        content=body,
        actions=[ui.Button("关闭", on_click=lambda _: on_close())],
    )


# --------------------------------------------------------------------------- 任务详情
def _meta_row(label: str, value: str) -> ui.Control:
    """详情里的一行：左边小字标签、右边正文。"""
    return ui.Row(
        spacing=ui.SPACE["3"],
        vertical_alignment=ui.CrossAxisAlignment.START,
        controls=[
            ui.Container(
                width=56,
                content=ui.Text(
                    label, size=ui.FONT_SIZE["small"], color=TEXT_SECONDARY
                ),
            ),
            ui.Text(value, size=ui.FONT_SIZE["body"], color=TEXT_PRIMARY, expand=True),
        ],
    )


def TaskDetailDialog(
    detail: TaskDetail,
    *,
    on_close: Callable[[], None],
    on_edit: TaskHandler,
    on_toggle: TaskHandler,
) -> ui.AlertDialog:
    """任务详情：只读信息 + 三个动作（关闭 / 编辑 / 勾选完成）。"""
    task = detail.task
    quadrant = task.quadrant.value
    due_text = (
        format_date_label(task.due_date) if task.due_date is not None else "不限期"
    )

    meta: list[ui.Control] = [
        _meta_row("象限", f"{QUADRANT_LABEL[quadrant]} · {QUADRANT_TRAIT[quadrant]}"),
        _meta_row("分类", CATEGORY_LABEL[task.category]),
        _meta_row("截止", due_text),
    ]
    if detail.is_subtask and detail.parent is not None:
        meta.append(_meta_row("父任务", detail.parent.title))
    if detail.has_children:
        meta.append(
            _meta_row("子任务", f"{detail.done_children}/{detail.children} 已完成")
        )
    meta.append(_meta_row("创建", format_timestamp(task.created_at)))
    if task.completed_at is not None:
        meta.append(_meta_row("完成", format_timestamp(task.completed_at)))

    labels = [item.strip() for item in task.labels.split(",") if item.strip()]
    extra: list[ui.Control] = []
    if labels:
        extra.append(
            ui.Row(
                wrap=True,
                spacing=ui.SPACE["1"],
                run_spacing=ui.SPACE["1"],
                controls=[badge(label, TEXT_SECONDARY, pill=True) for label in labels],
            )
        )
    if task.note.strip():
        extra.append(
            ui.Container(
                bgcolor=ui.Colors.SURFACE_CONTAINER_LOW,
                border_radius=ui.RADIUS["md"],
                padding=ui.Padding.all(ui.SPACE["3"]),
                content=ui.Text(
                    task.note.strip(),
                    size=ui.FONT_SIZE["small"],
                    color=TEXT_SECONDARY,
                ),
            )
        )

    status_chip = (
        badge("已完成", SUCCESS_TEXT, icon=ui.Icons.CHECK_CIRCLE)
        if detail.is_done
        else badge("进行中", CATEGORY_COLOR[task.category], icon=ui.Icons.TIMELAPSE)
    )

    return ui.AlertDialog(
        modal=True,
        title="任务详情",
        content=ui.Container(
            width=440,
            content=ui.Column(
                tight=True,
                spacing=ui.SPACE["3"],
                controls=[
                    ui.Row(
                        spacing=ui.SPACE["2"],
                        vertical_alignment=ui.CrossAxisAlignment.START,
                        controls=[
                            ui.Text(
                                task.title,
                                size=ui.FONT_SIZE["title"],
                                weight=ui.FontWeight.W_600,
                                color=TEXT_PRIMARY,
                                expand=True,
                            ),
                            status_chip,
                        ],
                    ),
                    ui.Column(tight=True, spacing=ui.SPACE["2"], controls=meta),
                    ui.Container(height=1, bgcolor=ui.Colors.OUTLINE_VARIANT),
                    *extra,
                ],
            ),
        ),
        actions=[
            ui.Button("关闭", on_click=lambda _: on_close()),
            ui.Button(
                "编辑",
                icon=ui.Icons.EDIT_OUTLINED,
                on_click=lambda _: on_edit(task.id or 0),
            ),
            ui.Button(
                "取消完成" if detail.is_done else "标记完成",
                icon=ui.Icons.UNDO if detail.is_done else ui.Icons.CHECK,
                style_type=(
                    ui.StyleType.DEFAULT if detail.is_done else ui.StyleType.PRIMARY
                ),
                on_click=lambda _: on_toggle(task.id or 0),
            ),
        ],
    )


# --------------------------------------------------------------------------- 页面
@ui.component
def CalendarPage(
    *,
    calendar: CalendarView,
    detail: TaskDetail | None,
    on_shift_month: Callable[[int], None],
    on_go_today: Callable[[], None],
    on_open_day: DayHandler,
    on_close_day: Callable[[], None],
    on_open_task: TaskHandler,
    on_close_detail: Callable[[], None],
    on_edit: TaskHandler,
    on_toggle: TaskHandler,
) -> ui.Control:
    """日历分区：一整屏月历 + 两个对话框（某一天 / 任务详情）。"""
    ui.use_dialog(
        DayDialog(calendar, on_close=on_close_day, on_open_task=on_open_task)
        if calendar.day_open is not None and detail is None
        else None
    )
    ui.use_dialog(
        TaskDetailDialog(
            detail, on_close=on_close_detail, on_edit=on_edit, on_toggle=on_toggle
        )
        if detail is not None
        else None
    )

    header_meta: list[ui.Control] = [
        _legend(SUCCESS_FILL, "已完成"),
        _legend(ui.Colors.PRIMARY, "待办"),
    ]
    if calendar.unscheduled:
        header_meta.append(
            ui.Text(
                f"{calendar.unscheduled} 项未排期",
                size=ui.FONT_SIZE["caption"],
                color=TEXT_MUTED,
                tooltip="这些任务没有截止日期，不会出现在日历上",
            )
        )

    return ui.Container(
        expand=True,
        bgcolor=ui.Colors.SURFACE_CONTAINER_LOW,
        padding=ui.Padding.only(
            left=ui.SPACE["5"], right=ui.SPACE["5"], top=ui.SPACE["4"], bottom=ui.SPACE["4"]
        ),
        content=ui.Column(
            spacing=ui.SPACE["3"],
            expand=True,
            controls=[
                ui.Row(
                    spacing=ui.SPACE["3"],
                    vertical_alignment=ui.CrossAxisAlignment.CENTER,
                    controls=[
                        ui.Column(
                            spacing=0,
                            tight=True,
                            controls=[
                                ui.Text(
                                    "日历",
                                    size=ui.FONT_SIZE["headline"],
                                    weight=ui.FontWeight.W_700,
                                    color=TEXT_PRIMARY,
                                ),
                                ui.Text(
                                    "做完的事记在它完成的那一天，待办记在它的截止日",
                                    size=ui.FONT_SIZE["caption"],
                                    color=TEXT_SECONDARY,
                                ),
                            ],
                        ),
                        ui.Container(expand=True),
                        *header_meta,
                        ui.Container(
                            padding=ui.Padding.symmetric(
                                horizontal=ui.SPACE["3"], vertical=ui.SPACE["1"]
                            ),
                            border_radius=ui.RADIUS["full"],
                            bgcolor=ui.accent_soft("primary"),
                            on_click=lambda _: on_go_today(),
                            tooltip="回到本月",
                            content=ui.Text(
                                "今天",
                                size=ui.FONT_SIZE["caption"],
                                weight=ui.FontWeight.W_600,
                                color=ui.Colors.PRIMARY,
                            ),
                        ),
                    ],
                ),
                _card(
                    content=ui.Column(
                        spacing=ui.SPACE["1"],
                        expand=True,
                        controls=[
                            ui.Row(
                                spacing=ui.SPACE["1"],
                                vertical_alignment=ui.CrossAxisAlignment.CENTER,
                                controls=[
                                    ui.Text(
                                        format_month_title(calendar.month),
                                        size=ui.FONT_SIZE["title"],
                                        weight=ui.FontWeight.W_600,
                                        color=TEXT_PRIMARY,
                                        expand=True,
                                    ),
                                    ui.IconButton(
                                        icon=ui.Icons.CHEVRON_LEFT,
                                        icon_size=ui.ICON_SIZE["lg"],
                                        width=28,
                                        height=28,
                                        padding=0,
                                        tooltip="上个月",
                                        icon_color=TEXT_SECONDARY,
                                        on_click=lambda _: on_shift_month(-1),
                                    ),
                                    ui.IconButton(
                                        icon=ui.Icons.CHEVRON_RIGHT,
                                        icon_size=ui.ICON_SIZE["lg"],
                                        width=28,
                                        height=28,
                                        padding=0,
                                        tooltip="下个月",
                                        icon_color=TEXT_SECONDARY,
                                        on_click=lambda _: on_shift_month(1),
                                    ),
                                ],
                            ),
                            ui.Row(
                                spacing=0,
                                controls=[
                                    ui.Container(
                                        expand=True,
                                        alignment=ui.Alignment.CENTER_LEFT,
                                        padding=ui.Padding.only(left=6, bottom=4),
                                        content=ui.Text(
                                            label,
                                            size=ui.FONT_SIZE["caption"],
                                            color=TEXT_SECONDARY,
                                            weight=ui.FontWeight.W_500,
                                        ),
                                    )
                                    for label in WEEKDAY_LABELS
                                ],
                            ),
                            MonthGrid(
                                calendar=calendar,
                                on_open_day=on_open_day,
                                on_open_task=on_open_task,
                            ),
                        ],
                    )
                ),
            ],
        ),
    )