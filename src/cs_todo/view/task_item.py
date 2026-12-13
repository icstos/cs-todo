"""任务条目：拖拽手柄、完成勾选、优先级、标题、分类标签与行内操作。

悬停只改状态、不直接改控件属性：组件树是 frozen 的，任何 ``control.update()``
都会抛异常；状态变化触发整行重渲染才是这套范式的正确写法。
"""
from __future__ import annotations

from collections.abc import Callable

import ui

from cs_todo.models.constants import CATEGORY_LABEL, PRIORITY_SHORT
from cs_todo.models.enums import TaskStatus
from cs_todo.models.task import Task
from cs_todo.view.design import (
    CATEGORY_COLOR,
    CATEGORY_ICON,
    DUE_COLOR,
    DUE_ICON,
    PRIORITY_COLOR,
    SUCCESS_TEXT,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)
from cs_todo.view.formatting import format_due

__all__ = ["TaskItem"]

type TaskHandler = Callable[[int], None]


@ui.component
def TaskItem(
    task: Task,
    on_toggle: TaskHandler,
    on_edit: TaskHandler,
    on_delete: TaskHandler,
) -> ui.Control:
    """单个任务行。"""
    hovered, set_hovered = ui.use_state(False)

    is_completed = task.status == TaskStatus.COMPLETED.value
    priority_color = PRIORITY_COLOR[task.priority]
    category_color = CATEGORY_COLOR[task.category]

    def handle_hover(event: ui.HoverEvent) -> None:
        # event.data 是 "true"/"false" 字符串，比较前先归一。
        value = str(getattr(event, "data", "")).lower() == "true"
        if value != hovered:
            set_hovered(value)

    labels = [item.strip() for item in task.labels.split(",") if item.strip()]

    body = ui.Row(
        controls=[
            ui.ReorderableDragHandle(
                content=ui.Icon(
                    ui.Icons.DRAG_INDICATOR,
                    size=ui.ICON_SIZE["lg"],
                    color=TEXT_MUTED,
                ),
                mouse_cursor=ui.MouseCursor.GRAB,
            ),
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
            ui.Container(
                width=8,
                height=8,
                border_radius=ui.RADIUS["sm"],
                bgcolor=priority_color,
                tooltip=PRIORITY_SHORT[task.priority],
            ),
            ui.Column(
                controls=[
                    ui.Text(
                        spans=[
                            ui.TextSpan(
                                text=task.title,
                                style=ui.TextStyle(
                                    size=ui.FONT_SIZE["body"],
                                    weight=ui.FontWeight.W_500,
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
            _badge(PRIORITY_SHORT[task.priority], priority_color),
            _badge(
                CATEGORY_LABEL[task.category],
                category_color,
                icon=CATEGORY_ICON[task.category],
            ),
            *([_due_badge(task)] if task.due_date else []),
            *(
                [
                    ui.Row(
                        controls=[
                            _badge(label, TEXT_SECONDARY, pill=True) for label in labels
                        ],
                        wrap=True,
                        spacing=ui.SPACE["2"],
                        run_spacing=ui.SPACE["1"],
                    )
                ]
                if labels
                else []
            ),
            _action(ui.Icons.EDIT_OUTLINED, "编辑", lambda _: on_edit(task.id)),
            _action(ui.Icons.DELETE_OUTLINE, "删除", lambda _: on_delete(task.id)),
        ],
        alignment=ui.MainAxisAlignment.START,
        vertical_alignment=ui.CrossAxisAlignment.CENTER,
        spacing=ui.SPACE["2"] + 2,
    )

    return ui.GestureDetector(
        content=ui.Container(
            content=body,
            padding=ui.Padding.symmetric(
                vertical=ui.SPACE["2"] + 2, horizontal=ui.SPACE["3"]
            ),
            border_radius=ui.RADIUS["lg"],
            bgcolor=ui.overlay(0.04) if hovered else ui.Colors.SURFACE,
            border=ui.Border.all(1, ui.Colors.OUTLINE_VARIANT),
            animate=ui.Animation(ui.DURATION["fast"], ui.AnimationCurve.EASE_OUT),
            on_hover=handle_hover,
        ),
        mouse_cursor=ui.MouseCursor.CLICK,
        on_double_tap=lambda _: on_edit(task.id),
    )


def _due_badge(task: Task) -> ui.Control:
    """截止日徽标：文案说"今天截止 / 逾期 2 天"，悬停给出完整日期。

    语气只影响颜色与图标；已完成的任务一律转成 muted —— 已经做完的事再喊
    "逾期"只是噪音。
    """
    due = task.due_date
    assert due is not None  # 调用点已判过空，这里只为类型收窄
    done = task.status == TaskStatus.COMPLETED.value
    text, tone = format_due(due, done=done)
    return _badge(
        text,
        # 已完成不喊逾期：语气一律回到 plain（次级文字）；这里不用 TEXT_MUTED，
        # 它是叠了透明度的角色值，再套一层 8% 底色会变脏
        DUE_COLOR["plain"] if done else DUE_COLOR[tone],
        icon=DUE_ICON[tone],
        tooltip=f"截止 {due.year}年{due.month}月{due.day}日",
    )


def _badge(
    text: str,
    color: str,
    *,
    icon: str | None = None,
    pill: bool = False,
    tooltip: str | None = None,
) -> ui.Control:
    """行内角标：淡底 + 同色文字，pill 形态用于用户自定义标签。"""
    content: ui.Control
    if icon is not None:
        content = ui.Row(
            controls=[
                ui.Icon(icon, size=ui.ICON_SIZE["xs"], color=color),
                ui.Text(text, size=11, color=color, weight=ui.FontWeight.W_500),
            ],
            spacing=4,
            tight=True,
        )
    else:
        content = ui.Text(text, size=11, color=color, weight=ui.FontWeight.W_600)

    return ui.Container(
        content=content,
        padding=ui.Padding.symmetric(vertical=2, horizontal=6),
        border_radius=ui.RADIUS["full"] if pill else ui.RADIUS["sm"],
        bgcolor=ui.Colors.with_opacity(0.08, color),
        tooltip=tooltip,
    )


def _action(icon: str, tooltip: str, on_click: Callable[[object], None]) -> ui.Control:
    """行末图标按钮：统一尺寸与留白，避免编辑/删除两枚大小不一。"""
    return ui.IconButton(
        icon=icon,
        icon_color=TEXT_SECONDARY,
        icon_size=ui.ICON_SIZE["md"],
        tooltip=tooltip,
        on_click=on_click,
        style=ui.ButtonStyle(padding=ui.Padding.all(6)),
    )
