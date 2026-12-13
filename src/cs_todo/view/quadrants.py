"""四象限看板：重要 × 紧急 的 2×2 视图，任务可以拖着换格、换位。

排列与艾森豪威尔矩阵严格一致：上排「重要」、下排「不重要」，左列「紧急」、
右列「不紧急」。于是"越靠左上越先做"这件事不需要图例解释 —— 眼睛自己就看得见。

一格的构成（视觉上也回答了"这是哪一格"）：

* **背脊 + 浅底** —— 左侧 3px 象限色竖条，整片铺 5.5% 同色底：分区一眼可辨，
  又不会把标题压成彩底；
* **抬头** —— 2×2 小图章（点亮当前格）+ 动作名 + 两个维度 + 条数 + 新建入口；
* **正文** —— 这一格的任务，未完成在前（顺序来自视图模型，视图不重排）。

拖放只有三种落点，每一种都只把「谁、落到哪一格、插到哪条之前」告诉视图模型：

=======  ==========================  ==========================================
落点     手势                        结果
=======  ==========================  ==========================================
某一行   拖到这一行上                插到它之前（象限内换位 / 跨象限换格）
空白处   拖到格子里没有行的地方      落到这一格末尾（跨象限时同时换象限）
格与格   从一格拖到另一格            只改被拖那一条，其余顺序原样保留
=======  ==========================  ==========================================

三个刻意的做法：

* **行高固定** —— 被拖走的行让出一个等高占位，列表不跳、眼睛不丢目标；
* **插入线常占位、悬停才上色** —— 上色不改尺寸，所以悬停不会把行挤得抖一下；
* **悬停态挂在最小的组件上** —— 划过一行只重绘这一行，整块看板不重建。
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

import ui

from cs_todo.models.constants import (
    CATEGORY_LABEL,
    QUADRANT_HINT,
    QUADRANT_LABEL,
    QUADRANT_TRAIT,
)
from cs_todo.models.enums import TaskStatus
from cs_todo.models.quadrant import Quadrant
from cs_todo.models.state import QuadrantGroup
from cs_todo.models.task import Task
from cs_todo.view.badges import badge, due_badge
from cs_todo.view.design import (
    CATEGORY_COLOR,
    QUADRANT_COLOR,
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

__all__ = ["QUADRANT_GRID", "QuadrantBoard", "QuadrantCard", "QuadrantRow"]

#: 2×2 的摆放：(行) 重要 / 不重要，(列) 紧急 / 不紧急。
QUADRANT_GRID: tuple[tuple[Quadrant, Quadrant], tuple[Quadrant, Quadrant]] = (
    (Quadrant.DO_NOW, Quadrant.SCHEDULE),
    (Quadrant.DELEGATE, Quadrant.LATER),
)

#: 图章：2×2 共四格，边长 7、间隙 2 —— 16px 见方，与正文同一基线。
_CELL = 7
_GAP = 2

#: 拖放分组名：四张卡片、每一行、每一枚拖拽源共用它，彼此才认得。
_GROUP = "cs-todo-quadrant"

#: 行高固定：行被拖走时让位的占位与它等高，整列不会往上跳一格。
_ROW_HEIGHT = 30

#: 插入线：始终占 2px，只在悬停时上色 —— 上色不改尺寸，悬停时行不会抖。
_LINE = 2

#: 拖拽时的标题条宽度：够读一个完整标题，又不至于挡住落点。
_GHOST_WIDTH = 250

type TaskHandler = Callable[[int], None]
type AddHandler = Callable[[Quadrant], None]
type MoveHandler = Callable[[int, Quadrant, int | None], None]


def dragged_id(event: Any) -> int | None:
    """从拖放事件里取出被拖任务的 id；取不到就返回 ``None``（当作没拖）。

    拖拽源把 id 放在自己的 ``data`` 上，落点通过 ``event.src`` 拿到它 ——
    落点自己的 ``data`` 留着说"我这条是谁"，两者不混用。
    """
    raw = getattr(getattr(event, "src", None), "data", None)
    try:
        return int(str(raw))
    except (TypeError, ValueError):
        return None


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
    on_move: MoveHandler,
) -> ui.Control:
    """2×2 看板：把四组任务摆进矩阵，每行等高、每列等宽。

    悬停落点集中在这一个状态上：一次拖拽只会点亮一格，四张卡片的"可落"提示
    也就只有一个 —— 比每格各自高亮更容易判断松手后会去哪。
    """
    over, set_over = ui.use_state(None)

    def hover(quadrant: Quadrant | None) -> None:
        if over != quadrant:
            set_over(quadrant)

    def move(task_id: int, quadrant: Quadrant, before_id: int | None) -> None:
        set_over(None)  # 落定后立刻熄灭提示：格子已经变了，亮着反而像没生效
        on_move(task_id, quadrant, before_id)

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
                        on_move=move,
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
    on_move: MoveHandler,
) -> ui.Control:
    """一格：背脊 + 抬头 + 任务列表（或落点提示）。

    ``active`` 由看板统一给：拖拽经过这一格时底色与描边各深一档，松手前就能
    看清会落在哪里。
    """
    quadrant = group.quadrant
    label = QUADRANT_LABEL[quadrant.value]
    color = QUADRANT_COLOR[quadrant.value]

    def will_accept(event: ui.DragWillAcceptEvent) -> bool:
        on_hover(quadrant)
        return True

    def leave(event: ui.DragTargetLeaveEvent) -> None:
        on_hover(None)

    def drop(event: ui.DragTargetEvent) -> None:
        task_id = dragged_id(event)
        if task_id is not None:
            on_move(task_id, quadrant, None)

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
                    key=f"qtask-{task.id}",
                    task=task,
                    color=color,
                    on_toggle=on_toggle,
                    on_edit=on_edit,
                    on_move=on_move,
                )
                for task in group.tasks
            ],
            # 行自带 2px 插入线 + 上下留白，列表这里不再加间距，一屏多装几行
            spacing=0,
            padding=ui.Padding.all(0),
            expand=True,
        )
        if group.tasks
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
            group=_GROUP,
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
    task: Task,
    color: str,
    on_toggle: TaskHandler,
    on_edit: TaskHandler,
    on_move: MoveHandler,
) -> ui.Control:
    """格子里的一行：拖拽源 + 插入落点。

    整行都能拖（勾选按钮自己吃掉点击），拖到别的行上就是"插到那条之前"。
    点击仍然进编辑 —— 没有发生拖动时，点击事件照常落到行上。
    """
    hovered, set_hovered = ui.use_state(False)
    targeted, set_targeted = ui.use_state(False)
    is_completed = task.status == TaskStatus.COMPLETED.value

    def handle_hover(event: ui.HoverEvent) -> None:
        value = str(getattr(event, "data", "")).lower() == "true"
        if value != hovered:
            set_hovered(value)

    def will_accept(event: ui.DragWillAcceptEvent) -> bool:
        set_targeted(True)
        return True

    def leave(event: ui.DragTargetLeaveEvent) -> None:
        set_targeted(False)

    def drop(event: ui.DragTargetEvent) -> None:
        set_targeted(False)
        task_id = dragged_id(event)
        if task_id is not None and task_id != task.id:
            on_move(task_id, task.quadrant, task.id)

    row = ui.Container(
        height=_ROW_HEIGHT,
        padding=ui.Padding.symmetric(horizontal=6),
        border_radius=ui.RADIUS["md"],
        bgcolor=(
            quadrant_tint(task.quadrant.value, QUADRANT_TINT_HOVER_ALPHA)
            if targeted
            else ui.overlay(0.04)
            if hovered
            else None
        ),
        on_click=lambda _: on_edit(task.id),
        on_hover=handle_hover,
        ink=True,
        content=ui.Row(
            controls=[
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
                                    color=TEXT_MUTED if is_completed else TEXT_PRIMARY,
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
                *([due_badge(task)] if task.due_date else []),
                ui.Container(
                    width=6,
                    height=6,
                    border_radius=ui.RADIUS["full"],
                    bgcolor=CATEGORY_COLOR[task.category],
                    tooltip=CATEGORY_LABEL[task.category],
                ),
            ],
            spacing=ui.SPACE["1"] + 2,
            vertical_alignment=ui.CrossAxisAlignment.CENTER,
        ),
    )

    return ui.Draggable(
        group=_GROUP,
        data=str(task.id),
        # 被拖走时留一个等高的空位：列表不塌，落点也不会因为"行没了"而整体上移
        content_when_dragging=ui.Container(height=_ROW_HEIGHT + _LINE),
        content_feedback=_ghost(task, color),
        content=ui.DragTarget(
            group=_GROUP,
            data=f"before:{task.id}",
            on_will_accept=will_accept,
            on_leave=leave,
            on_accept=drop,
            content=ui.Column(
                controls=[
                    ui.Container(
                        height=_LINE,
                        border_radius=ui.RADIUS["full"],
                        bgcolor=color if targeted else None,
                    ),
                    row,
                ],
                spacing=0,
                tight=True,
            ),
        ),
    )


def _ghost(task: Task, color: str) -> ui.Control:
    """拖拽时跟着指针的标题条：一眼认出拖的是哪一条、从哪一格来。"""
    return ui.Container(
        width=_GHOST_WIDTH,
        padding=ui.Padding.symmetric(horizontal=10, vertical=8),
        bgcolor=ui.Colors.SURFACE_CONTAINER_HIGH,
        border=ui.Border.all(1, quadrant_tint(task.quadrant.value, 0.45)),
        border_radius=ui.RADIUS["md"],
        shadow=ui.elevation(2),
        content=ui.Row(
            controls=[
                ui.Container(
                    width=3,
                    height=16,
                    border_radius=ui.RADIUS["full"],
                    bgcolor=color,
                ),
                ui.Container(
                    expand=True,
                    content=ui.Text(
                        task.title,
                        size=ui.FONT_SIZE["body"],
                        color=TEXT_PRIMARY,
                        max_lines=1,
                        overflow=ui.TextOverflow.ELLIPSIS,
                    ),
                ),
            ],
            spacing=ui.SPACE["2"],
            vertical_alignment=ui.CrossAxisAlignment.CENTER,
        ),
    )