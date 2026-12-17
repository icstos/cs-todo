"""行内徽标：列表行与四象限卡片共用同一套小角标。

同一个"截止日""分类""象限"在两种视图里必须长得一样 —— 否则切一次视图就要重新
认一遍颜色。这里只做视觉投影：文案来自 :mod:`models.constants`，颜色与图标来自
:mod:`view.design`，不含任何判断。
"""
from __future__ import annotations

import ui

from cs_todo.models.constants import (
    CATEGORY_LABEL,
    QUADRANT_HINT,
    QUADRANT_LABEL,
)
from cs_todo.models.enums import TaskStatus
from cs_todo.models.task import Task
from cs_todo.view.design import (
    CATEGORY_COLOR,
    CATEGORY_ICON,
    DUE_COLOR,
    DUE_ICON,
    QUADRANT_COLOR,
    QUADRANT_ICON,
    TEXT_SECONDARY,
)
from cs_todo.view.formatting import format_datetime_label, format_due

__all__ = [
    "badge",
    "category_badge",
    "due_badge",
    "progress_badge",
    "quadrant_badge",
]


def badge(
    text: str,
    color: str,
    *,
    icon: str | None = None,
    pill: bool = False,
    tooltip: str | None = None,
) -> ui.Control:
    """淡底 + 同色文字的角标；``pill`` 用于用户自定义标签。"""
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


def category_badge(task: Task) -> ui.Control:
    """分类角标：图标 + 名字。"""
    return badge(
        CATEGORY_LABEL[task.category],
        CATEGORY_COLOR[task.category],
        icon=CATEGORY_ICON[task.category],
    )


def quadrant_badge(task: Task) -> ui.Control:
    """象限角标：名字本身就是下一步动作，悬停给出"为什么"。

    已完成的任务一律转成次级色 —— 事情都做完了，"立即做"再红也只是噪音。
    """
    quadrant = task.quadrant.value
    done = task.status == TaskStatus.COMPLETED.value
    return badge(
        QUADRANT_LABEL[quadrant],
        TEXT_SECONDARY if done else QUADRANT_COLOR[quadrant],
        icon=QUADRANT_ICON[quadrant],
        tooltip=QUADRANT_HINT[quadrant],
    )


def progress_badge(done: int, total: int, color: str) -> ui.Control:
    """子任务进度角标：``1/3``，悬停说清是哪一边的数。

    父任务一眼要能看出"这摊子还剩多少"；把它放在标题旁边，而不是塞进行末的
    一堆角标里 —— 它说的是这一条任务自己，不是它的分类或期限。
    """
    return badge(
        f"{done}/{total}",
        color,
        icon=(
            ui.Icons.CHECK_CIRCLE_OUTLINE
            if done == total
            else ui.Icons.SUBDIRECTORY_ARROW_RIGHT
        ),
        tooltip=f"{total} 条子任务，已完成 {done} 条",
    )


def due_badge(task: Task) -> ui.Control:
    """截止时间角标：文案说"今天 18:00 截止 / 逾期 2 小时"，悬停给出完整日期与时刻。

    语气只影响颜色与图标；已完成的任务一律转成 muted —— 已经做完的事再喊
    "逾期"只是噪音。只定日期的全天任务文案与升级前逐字一致。
    """
    due = task.due_date
    assert due is not None  # 调用点已判过空，这里只为类型收窄
    done = task.status == TaskStatus.COMPLETED.value
    text, tone = format_due(due, task.due_time, done=done)
    return badge(
        text,
        # 已完成不喊逾期：语气一律回到 plain（次级文字）；这里不用 TEXT_MUTED，
        # 它是叠了透明度的角色值，再套一层 8% 底色会变脏
        DUE_COLOR["plain"] if done else DUE_COLOR[tone],
        icon=DUE_ICON[tone],
        tooltip=f"截止 {format_datetime_label(due, task.due_time)}",
    )