"""列表任务行：勾选、标题、子任务进度、角标与行内操作。

两种形态共用一套排版，只差两处：**子任务缩进一格**、手柄换成 ``↳`` 这样的向导图标，
父任务标题后面多一枚 ``1/3`` 的进度角标。这样一眼就能看出"哪条属于谁"，
不必再画树线。

拖拽交给 :mod:`view.dragdrop` 的 :class:`~cs_todo.view.dragdrop.DragRow`：
拖到某条的上沿 = 排到它前面，拖到它身上 = 收成子任务，拖到底部空白 = 独立任务。
能抓的是行首那一整条左侧区域（手柄图标 + 行首留白），不是图标那一小块。

悬停只改状态、不直接改控件属性：组件树是 frozen 的，任何 ``control.update()``
都会抛异常；状态变化触发整行重渲染才是这套范式的正确写法。
"""
from __future__ import annotations

from collections.abc import Callable

import ui
from ui.core.events import truthy

from cs_todo.models.enums import TaskStatus
from cs_todo.models.state import TaskRow
from cs_todo.view.badges import badge, category_badge, due_badge, progress_badge
from cs_todo.view.design import (
    QUADRANT_COLOR,
    SUCCESS_TEXT,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    quadrant_tint,
)
from cs_todo.view.dragdrop import DRAG_ZONE_WIDTH, DragRow, DropIntent, task_ghost

__all__ = ["TaskRowItem"]

#: 子任务相对父任务缩进的像素：一粒图标那么宽，正好把"它属于上面那条"说出来。
SUBTASK_INDENT: int = 22

type TaskHandler = Callable[[int], None]
type DropHandler = Callable[[int, DropIntent, int], None]


@ui.component
def TaskRowItem(
    row: TaskRow,
    *,
    on_toggle: TaskHandler,
    on_edit: TaskHandler,
    on_delete: TaskHandler,
    on_add_child: TaskHandler,
    on_promote: TaskHandler,
    on_drop: DropHandler,
) -> ui.Control:
    """一条任务（父任务或子任务）。"""
    hovered, set_hovered = ui.use_state(False)

    task = row.task
    is_completed = task.status == TaskStatus.COMPLETED.value
    quadrant = task.quadrant.value
    accent = QUADRANT_COLOR[quadrant]

    def handle_hover(event: ui.HoverEvent) -> None:
        # 悬停载荷可能是 bool，也可能是 "true"/"false" 字符串；交给 cs-ui 归一。
        value = truthy(event.data)
        if value != hovered:
            set_hovered(value)

    labels = [item.strip() for item in task.labels.split(",") if item.strip()]

    def body(handle_view: ui.Control, nesting: bool) -> ui.Control:
        """行内容；``handle_view`` 是行首那枚手柄图标，``nesting`` 为真时换成"收进来"的样子。"""
        return ui.GestureDetector(
            content=ui.Container(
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
                            icon_size=ui.ICON_SIZE["xl"],
                            tooltip="标记未完成" if is_completed else "标记完成",
                            on_click=lambda _: on_toggle(task.id),
                            style=ui.ButtonStyle(padding=ui.Padding.all(6)),
                        ),
                        ui.Column(
                            controls=[
                                ui.Row(
                                    controls=[
                                        ui.Text(
                                            spans=[
                                                ui.TextSpan(
                                                    text=task.title,
                                                    style=ui.TextStyle(
                                                        size=ui.FONT_SIZE["body"],
                                                        weight=ui.FontWeight.W_500,
                                                        color=(
                                                            TEXT_MUTED
                                                            if is_completed
                                                            else TEXT_PRIMARY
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
                                            expand=True,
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
                                    ],
                                    spacing=ui.SPACE["2"],
                                    vertical_alignment=ui.CrossAxisAlignment.CENTER,
                                ),
                                *(
                                    [
                                        ui.Text(
                                            value=task.note,
                                            size=ui.FONT_SIZE["caption"],
                                            color=TEXT_MUTED,
                                            max_lines=1,
                                            overflow=ui.TextOverflow.ELLIPSIS,
                                            italic=True,
                                        )
                                    ]
                                    if task.note
                                    else []
                                ),
                            ],
                            spacing=2,
                            alignment=ui.MainAxisAlignment.CENTER,
                            expand=True,
                        ),
                        category_badge(task),
                        *([due_badge(task)] if task.due_date else []),
                        *(
                            [
                                ui.Row(
                                    controls=[
                                        badge(label, TEXT_SECONDARY, pill=True)
                                        for label in labels
                                    ],
                                    wrap=True,
                                    spacing=ui.SPACE["2"],
                                    run_spacing=ui.SPACE["1"],
                                )
                            ]
                            if labels
                            else []
                        ),
                        _action(
                            (
                                ui.Icons.FORMAT_INDENT_DECREASE
                                if row.is_subtask
                                else ui.Icons.SUBDIRECTORY_ARROW_RIGHT
                            ),
                            "提升为独立任务" if row.is_subtask else "新建子任务",
                            (
                                (lambda _: on_promote(task.id))
                                if row.is_subtask
                                else (lambda _: on_add_child(task.id))
                            ),
                        ),
                        _action(ui.Icons.EDIT_OUTLINED, "编辑", lambda _: on_edit(task.id)),
                        _action(
                            ui.Icons.DELETE_OUTLINE, "删除", lambda _: on_delete(task.id)
                        ),
                    ],
                    alignment=ui.MainAxisAlignment.START,
                    vertical_alignment=ui.CrossAxisAlignment.CENTER,
                    spacing=ui.SPACE["2"] + 2,
                ),
                padding=ui.Padding.only(
                    left=ui.SPACE["3"] + (SUBTASK_INDENT if row.is_subtask else 0),
                    right=ui.SPACE["3"],
                    top=ui.SPACE["2"] + 2,
                    bottom=ui.SPACE["2"] + 2,
                ),
                border_radius=ui.RADIUS["lg"],
                bgcolor=(
                    quadrant_tint(quadrant, 0.12)
                    if nesting
                    else ui.overlay(0.04)
                    if hovered
                    else ui.Colors.SURFACE
                ),
                # 描边只换颜色不换厚度：悬停到"收进来"时行不会跳一下
                border=ui.Border.all(
                    1, accent if nesting else ui.Colors.OUTLINE_VARIANT
                ),
                animate=ui.Animation(ui.DURATION["fast"], ui.AnimationCurve.EASE_OUT),
                on_hover=handle_hover,
            ),
            mouse_cursor=ui.MouseCursor.CLICK,
            on_double_tap=lambda _: on_edit(task.id),
        )

    return DragRow(
        key=f"task-{task.id}",
        task_id=task.id,
        color=ui.Colors.PRIMARY,
        ghost=task_ghost(task, accent),
        handle=(
            ui.Icons.SUBDIRECTORY_ARROW_RIGHT
            if row.is_subtask
            else ui.Icons.DRAG_INDICATOR
        ),
        handle_size=ui.ICON_SIZE["md"],
        # 拖拽区从行的左边缘起算：子任务多出来的那段缩进属于"行首留白"，
        # 也算在里面，手指落在缩进上一样能拖。
        zone_width=DRAG_ZONE_WIDTH + (SUBTASK_INDENT if row.is_subtask else 0),
        render=body,
        # 只有"子任务"不能当父级；已经有子任务的父任务照样能再收一个
        can_host=not row.is_subtask,
        on_drop=on_drop,
        # 点在上沿那条落在带上时，和点行身一样进编辑 —— 不留看不见的死区
        on_tap=lambda: on_edit(task.id),
    )


def _action(icon: str, tooltip: str, on_click: Callable[[object], None]) -> ui.Control:
    """行末图标按钮：统一尺寸与留白，避免几枚按钮大小不一。"""
    return ui.IconButton(
        icon=icon,
        icon_color=TEXT_SECONDARY,
        icon_size=ui.ICON_SIZE["md"],
        tooltip=tooltip,
        on_click=on_click,
        style=ui.ButtonStyle(padding=ui.Padding.all(6)),
    )