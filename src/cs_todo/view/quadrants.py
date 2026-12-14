"""四象限看板：重要 × 紧急 的 2×2 视图，任务可以拖着换格、换位、换层级。

排列与艾森豪威尔矩阵严格一致：上排「重要」、下排「不重要」，左列「紧急」、
右列「不紧急」。于是"越靠左上越先做"这件事不需要图例解释 —— 眼睛自己就看得见。

一格的构成（视觉上也回答了"这是哪一格"）：

* **背脊 + 浅底** —— 左侧 3px 象限色竖条，整片铺 5.5% 同色底：分区一眼可辨，
  又不会把标题压成彩底；
* **抬头** —— 2×2 小图章（点亮当前格）+ 动作名 + 两个维度 + 条数 + 新建入口；
* **正文** —— 这一格的任务行，未完成在前；子任务缩进一格、紧跟父任务。

拖放只有三种落点，每一种都只把「谁、落到哪一格、插到哪条之前、挂到哪条下面」
告诉视图模型（:class:`~cs_todo.view.dragdrop.PlaceHandler`）：

=========  ==============================  ======================================
落点       手势                            结果
=========  ==============================  ======================================
某一行     拖到这一行的上沿                插到它前面（同级；跟着它的父级走）
某一行     拖到这一行身上                  收成它的子任务（仅顶级任务能接）
空白处     拖到格子里没有行的地方          独立任务，落到这一格末尾
=========  ==============================  ======================================

落点的判定与高亮由 :class:`~cs_todo.view.dragdrop.DragRow` 统一负责，这里只管
"这一格是哪个象限、放在哪一格"。
"""
from __future__ import annotations

from collections.abc import Callable

import ui

from cs_todo.models.constants import (
    QUADRANT_HINT,
    QUADRANT_LABEL,
    QUADRANT_TRAIT,
)
from cs_todo.models.enums import TaskStatus
from cs_todo.models.quadrant import Quadrant
from cs_todo.models.state import QuadrantGroup, TaskRow
from cs_todo.models.task import Task
from cs_todo.view.badges import badge, due_badge, progress_badge
from cs_todo.view.design import (
    CATEGORY_COLOR,
    QUADRANT_COLOR,
    QUADRANT_FILL,
    QUADRANT_EDGE_ALPHA,
    QUADRANT_EDGE_HOVER_ALPHA,
    QUADRANT_SPINE_ALPHA,
    QUADRANT_TINT_ALPHA,
    QUADRANT_TINT_HOVER_ALPHA,
    QUADRANT_TRACK,
    SUCCESS_TEXT,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    quadrant_tint,
)
from cs_todo.view.dragdrop import (
    HANDLE_BOX,
    DragRow,
    DropIntent,
    PlaceHandler,
    dragged_task_id,
    task_ghost,
)

__all__ = ["QUADRANT_GRID", "QuadrantBoard", "QuadrantCard", "QuadrantRow"]

#: 2×2 的摆放：(行) 重要 / 不重要，(列) 紧急 / 不紧急。
QUADRANT_GRID: tuple[tuple[Quadrant, Quadrant], tuple[Quadrant, Quadrant]] = (
    (Quadrant.DO_NOW, Quadrant.SCHEDULE),
    (Quadrant.DELEGATE, Quadrant.LATER),
)

#: 图章：2×2 共四格，边长 7、间隙 2 —— 16px 见方，与正文同一基线。
_CELL = 7
_GAP = 2

#: 行高固定：行被拖走时让位的占位与它等高，整列不会往上跳一格。
_ROW_HEIGHT = 30

#: 子任务的缩进：一粒图标那么宽，读得出"它属于上面那条"。
_SUBTASK_INDENT = 18

#: 拖拽区宽度：格子里的行首留白只有 6，右边缘紧接着就是"完成圆点" —— 拖拽区也
#: 到圆点前为止，多伸一点就会把勾选的点击吃掉。子任务按缩进再加宽。
_DRAG_ZONE = 6 + HANDLE_BOX + 6

type TaskHandler = Callable[[int], None]
type AddHandler = Callable[[Quadrant], None]


def _glyph(quadrant: Quadrant) -> ui.Control:
    """四象限小图章：点亮当前格，其余格只留一道浅色。

    它同时是图例与位置指示 —— 用户不必读文字就知道自己在这一格的哪一角。
    """
    color = QUADRANT_COLOR[quadrant.value]
    return ui.Column(
        controls=[
            ui.Row(
                controls=[_cell(q == quadrant, color) for q in row],
                spacing=_GAP,
                tight=True,
            )
            for row in QUADRANT_GRID
        ],
        spacing=_GAP,
        tight=True,
    )


def _cell(active: bool, color: str) -> ui.Control:
    """图章里的一格：当前格实色，其余只描一道浅边。

    未选中用描边而不是淡底：7px 见方的小块里，20% 左右的灰底几乎看不出形状，
    而 1px 描边在这个尺寸仍然读得出"这里还有一格"。
    """
    return ui.Container(
        width=_CELL,
        height=_CELL,
        border_radius=2,
        bgcolor=color if active else None,
        border=None if active else ui.Border.all(1, QUADRANT_TRACK),
    )


@ui.component
def QuadrantBoard(
    groups: tuple[QuadrantGroup, ...],
    *,
    on_toggle: TaskHandler,
    on_edit: TaskHandler,
    on_add: AddHandler,
    on_add_child: TaskHandler,
    on_place: PlaceHandler,
) -> ui.Control:
    """2×2 看板：把四组任务摆进矩阵，每行等高、每列等宽。

    悬停落点集中在这一个状态上：一次拖拽只会点亮一格，四张卡片的"可落"提示
    也就只有一个 —— 比每格各自高亮更容易判断松手后会去哪。
    """
    over, set_over = ui.use_state(None)

    def hover(quadrant: Quadrant | None) -> None:
        if over != quadrant:
            set_over(quadrant)

    by_quadrant = {group.quadrant: group for group in groups}
    return ui.Column(
        controls=[
            ui.Row(
                controls=[
                    QuadrantCard(
                        key=f"quadrant-{quadrant.value}",
                        group=by_quadrant[quadrant],
                        active=over == quadrant,
                        on_hover=hover,
                        on_toggle=on_toggle,
                        on_edit=on_edit,
                        on_add=on_add,
                        on_add_child=on_add_child,
                        on_place=on_place,
                    )
                    for quadrant in row
                ],
                spacing=ui.SPACE["3"],
                expand=True,
                vertical_alignment=ui.CrossAxisAlignment.STRETCH,
            )
            for row in QUADRANT_GRID
        ],
        spacing=ui.SPACE["3"],
        expand=True,
    )


@ui.component
def QuadrantCard(
    group: QuadrantGroup,
    *,
    active: bool,
    on_hover: Callable[[Quadrant | None], None],
    on_toggle: TaskHandler,
    on_edit: TaskHandler,
    on_add: AddHandler,
    on_add_child: TaskHandler,
    on_place: PlaceHandler,
) -> ui.Control:
    """一格：背脊 + 抬头 + 任务列表（或落点提示）。

    ``active`` 由看板统一给：拖拽经过这一格时底色与描边各深一档，松手前就能
    看清会落在哪里。
    """
    quadrant = group.quadrant
    label = QUADRANT_LABEL[quadrant.value]
    color = QUADRANT_COLOR[quadrant.value]
    by_id = {row.task.id: row.task for row in group.rows}

    def will_accept(event: ui.DragWillAcceptEvent) -> bool:
        on_hover(quadrant)
        return True

    def leave(event: ui.DragTargetLeaveEvent) -> None:
        on_hover(None)

    def drop(event: ui.DragTargetEvent) -> None:
        """落在空白处：独立任务，落到这一格末尾。"""
        on_hover(None)
        task_id = dragged_task_id(event)
        if task_id is not None:
            on_place(task_id, quadrant=quadrant)

    def drop_on_row(task_id: int, intent: DropIntent, target_id: int) -> None:
        """落在某一行上：上面那条线是排序，其余是"收成子任务"。"""
        on_hover(None)
        target = by_id.get(target_id)
        if target is None:
            return
        if intent is DropIntent.NEST:
            on_place(task_id, quadrant=quadrant, parent_id=target_id)
        else:
            on_place(
                task_id,
                quadrant=quadrant,
                parent_id=target.parent_id,
                before_id=target_id,
            )

    header = ui.Row(
        controls=[
            _glyph(quadrant),
            ui.Text(
                label,
                size=ui.FONT_SIZE["body"],
                weight=ui.FontWeight.W_600,
                color=TEXT_PRIMARY,
                tooltip=QUADRANT_HINT[quadrant.value],
            ),
            ui.Text(
                QUADRANT_TRAIT[quadrant.value],
                size=ui.FONT_SIZE["caption"],
                color=TEXT_SECONDARY,
            ),
            badge(str(group.count), color, tooltip=f"{label}：{group.count} 条"),
            ui.Container(expand=True),
            ui.IconButton(
                icon=ui.Icons.ADD,
                icon_color=TEXT_SECONDARY,
                icon_size=ui.ICON_SIZE["md"],
                tooltip=f"在「{label}」里新建任务",
                on_click=lambda _: on_add(quadrant),
                style=ui.ButtonStyle(padding=ui.Padding.all(4)),
            ),
        ],
        spacing=ui.SPACE["2"],
        vertical_alignment=ui.CrossAxisAlignment.CENTER,
    )

    body: ui.Control = (
        ui.ListView(
            controls=[
                QuadrantRow(
                    key=f"qtask-{row.task.id}",
                    row=row,
                    color=color,
                    on_toggle=on_toggle,
                    on_edit=on_edit,
                    on_add_child=on_add_child,
                    on_drop=drop_on_row,
                )
                for row in group.rows
            ],
            # 行自带插入线与留白，列表这里不再加间距，一屏多装几行
            spacing=0,
            padding=ui.Padding.all(0),
            expand=True,
        )
        if group.rows
        else _drop_hint(color)
    )

    return ui.Container(
        # 分格的 flex 位要落在 Container 上：DragTarget 本身不参与 flex，
        # 直接给它 expand 会按内容收缩成一条缝（实测）。
        expand=True,
        bgcolor=quadrant_tint(
            quadrant.value,
            QUADRANT_TINT_HOVER_ALPHA if active else QUADRANT_TINT_ALPHA,
        ),
        border=ui.Border.all(
            1,
            quadrant_tint(
                quadrant.value,
                QUADRANT_EDGE_HOVER_ALPHA if active else QUADRANT_EDGE_ALPHA,
            ),
        ),
        border_radius=ui.RADIUS["lg"],
        # 背脊要贴着圆角裁切，不然四角会冒出一点直角
        clip_behavior=ui.ClipBehavior.ANTI_ALIAS,
        content=ui.DragTarget(
            group="cs-todo-tasks",
            data=f"card:{quadrant.value}",
            on_will_accept=will_accept,
            on_leave=leave,
            on_accept=drop,
            content=ui.Row(
                controls=[
                    ui.Container(
                        width=3,
                        bgcolor=quadrant_tint(quadrant.value, QUADRANT_SPINE_ALPHA),
                    ),
                    ui.Container(
                        expand=True,
                        padding=ui.Padding.only(
                            left=ui.SPACE["3"],
                            right=ui.SPACE["2"],
                            top=ui.SPACE["2"],
                            bottom=ui.SPACE["2"],
                        ),
                        content=ui.Column(
                            controls=[
                                header,
                                ui.Container(
                                    height=1,
                                    bgcolor=quadrant_tint(quadrant.value, 0.16),
                                ),
                                body,
                            ],
                            spacing=ui.SPACE["2"],
                            expand=True,
                        ),
                    ),
                ],
                spacing=0,
                expand=True,
                vertical_alignment=ui.CrossAxisAlignment.STRETCH,
            ),
        ),
    )


def _drop_hint(color: str) -> ui.Control:
    """空格的落点提示：一句话说清"可以拖进来，也可以点右上角 + 新建"。

    只留两行 —— 最小窗口（820×560）里一格的正文区只有九十来像素高，
    三行会顶到卡片边上被裁掉。
    """
    return ui.Container(
        expand=True,
        alignment=ui.Alignment.CENTER,
        content=ui.Column(
            controls=[
                ui.Icon(
                    ui.Icons.MOVE_TO_INBOX_OUTLINED,
                    size=ui.ICON_SIZE["xl"],
                    color=ui.Colors.with_opacity(0.45, color),
                ),
                ui.Text(
                    "拖到这里，或点 + 新建",
                    size=ui.FONT_SIZE["caption"],
                    color=TEXT_MUTED,
                    text_align=ui.TextAlign.CENTER,
                ),
            ],
            spacing=ui.SPACE["1"],
            horizontal_alignment=ui.CrossAxisAlignment.CENTER,
            tight=True,
        ),
    )


@ui.component
def QuadrantRow(
    *,
    row: TaskRow,
    color: str,
    on_toggle: TaskHandler,
    on_edit: TaskHandler,
    on_add_child: TaskHandler,
    on_drop: Callable[[int, DropIntent, int], None],
) -> ui.Control:
    """格子里的一行：可拖、可接；子任务缩进一格并带 ``1/3`` 进度。"""
    hovered, set_hovered = ui.use_state(False)
    task = row.task
    is_completed = task.status == TaskStatus.COMPLETED.value

    def handle_hover(event: ui.HoverEvent) -> None:
        value = str(getattr(event, "data", "")).lower() == "true"
        if value != hovered:
            set_hovered(value)

    def body(handle_view: ui.Control, nesting: bool) -> ui.Control:
        return ui.Container(
            height=_ROW_HEIGHT,
            padding=ui.Padding.only(
                left=6 + (_SUBTASK_INDENT if row.is_subtask else 0),
                right=6,
            ),
            border_radius=ui.RADIUS["md"],
            bgcolor=(
                quadrant_tint(task.quadrant.value, QUADRANT_TINT_HOVER_ALPHA + 0.06)
                if nesting
                else ui.overlay(0.04)
                if hovered
                else None
            ),
            # 描边只在"收进来"时出现：1px 画在盒子内侧，行不会因此变高
            border=(
                ui.Border.all(1, QUADRANT_FILL[task.quadrant.value])
                if nesting
                else None
            ),
            on_click=lambda _: on_edit(task.id),
            on_hover=handle_hover,
            ink=True,
            content=ui.Row(
                controls=[
                    handle_view,
                    ui.IconButton(
                        icon=(
                            ui.Icons.CHECK_CIRCLE
                            if is_completed
                            else ui.Icons.RADIO_BUTTON_UNCHECKED
                        ),
                        icon_color=SUCCESS_TEXT if is_completed else TEXT_MUTED,
                        icon_size=ui.ICON_SIZE["md"],
                        tooltip="标记未完成" if is_completed else "标记完成",
                        on_click=lambda _: on_toggle(task.id),
                        # 卡片的格子要装得下七八行：把 Material 默认的 40×40 触控框收窄
                        style=ui.ButtonStyle(padding=ui.Padding.all(0)),
                        width=22,
                        height=22,
                        visual_density=ui.VisualDensity.COMPACT,
                    ),
                    ui.Container(
                        expand=True,
                        content=ui.Text(
                            spans=[
                                ui.TextSpan(
                                    text=task.title,
                                    style=ui.TextStyle(
                                        size=ui.FONT_SIZE["body"],
                                        color=(
                                            TEXT_MUTED if is_completed else TEXT_PRIMARY
                                        ),
                                        decoration=(
                                            ui.TextDecoration.LINE_THROUGH
                                            if is_completed
                                            else None
                                        ),
                                    ),
                                )
                            ],
                            max_lines=1,
                            overflow=ui.TextOverflow.ELLIPSIS,
                        ),
                    ),
                    *(
                        [
                            progress_badge(
                                row.done_children,
                                row.children,
                                ui.Colors.PRIMARY
                                if row.done_children == row.children
                                else TEXT_SECONDARY,
                            )
                        ]
                        if row.has_children
                        else []
                    ),
                    *([due_badge(task)] if task.due_date else []),
                    ui.Container(
                        width=6,
                        height=6,
                        border_radius=ui.RADIUS["full"],
                        bgcolor=CATEGORY_COLOR[task.category],
                        tooltip="分类",
                    ),
                    *(
                        [
                            ui.IconButton(
                                icon=ui.Icons.ADD,
                                icon_color=TEXT_SECONDARY,
                                icon_size=ui.ICON_SIZE["sm"],
                                tooltip="在这里新建子任务",
                                on_click=lambda _: on_add_child(task.id),
                                style=ui.ButtonStyle(padding=ui.Padding.all(2)),
                                width=22,
                                height=22,
                                visual_density=ui.VisualDensity.COMPACT,
                            )
                        ]
                        if hovered and not row.is_subtask
                        else []
                    ),
                ],
                spacing=ui.SPACE["1"] + 2,
                vertical_alignment=ui.CrossAxisAlignment.CENTER,
            ),
        )

    return DragRow(
        task_id=task.id,
        # 插入带统一走品牌主色：它的意思是"插在这里"，与哪一格无关；
        # 灰色象限（稍后做）用自身的颜色画这条带，几乎看不见。
        color=ui.Colors.PRIMARY,
        ghost=task_ghost(task, color),
        handle=(
            ui.Icons.SUBDIRECTORY_ARROW_RIGHT
            if row.is_subtask
            else ui.Icons.DRAG_INDICATOR
        ),
        handle_size=ui.ICON_SIZE["sm"],
        zone_width=_DRAG_ZONE + (_SUBTASK_INDENT if row.is_subtask else 0),
        render=body,
        can_host=not row.is_subtask,
        on_drop=on_drop,
        on_tap=lambda: on_edit(task.id),
    )