"""四象限看板：重要 × 紧急 的 2×2 视图。

排列与艾森豪威尔矩阵严格一致：上排「重要」、下排「不重要」，左列「紧急」、
右列「不紧急」。于是"越靠左上越先做"这件事不需要图例解释 —— 眼睛自己就看得见。

每张卡片的三件事：

* **抬头**：一枚小图章（2×2 里点亮当前格）+ 动作名 + 两个维度 + 条数 + 新建入口；
* **正文**：这一格的任务，未完成在前（顺序来自视图模型，视图不重排）；
* **空态**：只留一句"暂无任务"，不画骨架、不摆按钮 —— 安静的格子比空控件更清楚。

卡片与任务行都是独立组件，悬停状态挂在各自身上：划过一行只重绘这一行。
"""
from __future__ import annotations

from collections.abc import Callable

import ui

from cs_todo.models.constants import (
    CATEGORY_LABEL,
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
    QUADRANT_TRACK,
    SUCCESS_TEXT,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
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

type TaskHandler = Callable[[int], None]
type AddHandler = Callable[[Quadrant], None]


def _glyph(quadrant: Quadrant) -> ui.Control:
    """四象限小图章：点亮当前格，其余格只留一道浅色。

    它同时是图例与位置指示 —— 用户不必读文字就知道自己在这一格的哪一角。
    """
    quadrants = QUADRANT_GRID
    color = QUADRANT_COLOR[quadrant.value]
    return ui.Column(
        controls=[
            ui.Row(
                controls=[_cell(q == quadrant, color) for q in row],
                spacing=_GAP,
                tight=True,
            )
            for row in quadrants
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
) -> ui.Control:
    """2×2 看板：把四组任务摆进矩阵，每行等高、每列等宽。"""
    by_quadrant = {group.quadrant: group for group in groups}
    return ui.Column(
        controls=[
            ui.Row(
                controls=[
                    QuadrantCard(
                        key=f"quadrant-{quadrant.value}",
                        group=by_quadrant[quadrant],
                        on_toggle=on_toggle,
                        on_edit=on_edit,
                        on_add=on_add,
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
    on_toggle: TaskHandler,
    on_edit: TaskHandler,
    on_add: AddHandler,
) -> ui.Control:
    """一格：抬头 + 任务列表（或空态）。"""
    quadrant = group.quadrant
    label = QUADRANT_LABEL[quadrant.value]
    color = QUADRANT_COLOR[quadrant.value]

    header = ui.Row(
        controls=[
            _glyph(quadrant),
            ui.Text(
                label,
                size=ui.FONT_SIZE["body"],
                weight=ui.FontWeight.W_600,
                color=TEXT_PRIMARY,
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
                    on_toggle=on_toggle,
                    on_edit=on_edit,
                )
                for task in group.tasks
            ],
            # 行自带上下内边距，列表这里不再加间距，一屏多装几行
            spacing=0,
            padding=ui.Padding.all(0),
            expand=True,
        )
        if group.tasks
        else ui.Container(
            expand=True,
            alignment=ui.Alignment.CENTER,
            content=ui.Text(
                "暂无任务",
                size=ui.FONT_SIZE["small"],
                color=TEXT_MUTED,
            ),
        )
    )

    return ui.Container(
        expand=True,
        # 描边带上象限色（约 1/4 不透明度）：四格一眼分得开，又不至于变成四张彩纸
        border=ui.Border.all(1, ui.Colors.with_opacity(0.28, color)),
        border_radius=ui.RADIUS["lg"],
        padding=ui.Padding.all(ui.SPACE["3"]),
        bgcolor=ui.Colors.SURFACE,
        # 不在整张卡片上挂 tooltip：行内的截止日徽标自带说明，外层再挂一个会把它盖掉。
        content=ui.Column(controls=[header, body], spacing=ui.SPACE["2"], expand=True),
    )


@ui.component
def QuadrantRow(*, task: Task, on_toggle: TaskHandler, on_edit: TaskHandler) -> ui.Control:
    """格子里的一行：勾选、标题、截止日与分类色点；点整行进编辑。"""
    hovered, set_hovered = ui.use_state(False)
    is_completed = task.status == TaskStatus.COMPLETED.value

    def handle_hover(event: ui.HoverEvent) -> None:
        value = str(getattr(event, "data", "")).lower() == "true"
        if value != hovered:
            set_hovered(value)

    return ui.Container(
        padding=ui.Padding.symmetric(vertical=2, horizontal=6),
        border_radius=ui.RADIUS["md"],
        bgcolor=ui.overlay(0.04) if hovered else None,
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
