"""筛选栏：分类、状态、专注模式与新建入口。

分类 / 状态用 :class:`ui.SegmentedButton` 做分段选择：显示文案与逻辑值分开
（"工作" ↔ ``work``），选中态由外部状态决定，本组件不保存任何筛选条件。

专注模式 = 第一象限（重要且紧急）的未完成任务。它是一枚开关而不是筛选档位，
所以做成可切换的胶囊，颜色直接借用「立即做」的语义色。
"""
from __future__ import annotations

from collections.abc import Callable

import ui

from cs_todo.models.constants import CATEGORY_LABEL, STATUS_LABEL
from cs_todo.models.enums import Category, FilterStatus
from cs_todo.models.quadrant import Quadrant
from cs_todo.view.design import QUADRANT_COLOR, QUADRANT_FILL, QUADRANT_ON
from cs_todo.view.segments import ChoiceHandler, SegmentedChoice

__all__ = ["FilterBar"]

# 分类选项：逻辑值 → 展示文案。分段里不放图标 —— 四个小图标叠在一起只会让
# 文字左右不齐，而分类色点已经在每一行的角标里出现过了。
_CATEGORIES: tuple[tuple[str, str, ui.IconData | None], ...] = tuple(
    (value, label, None)
    for value, label in (
        ("all", "全部"),
        (Category.WORK.value, CATEGORY_LABEL[Category.WORK.value]),
        (Category.STUDY.value, CATEGORY_LABEL[Category.STUDY.value]),
        (Category.LIFE.value, CATEGORY_LABEL[Category.LIFE.value]),
    )
)
_STATUSES: tuple[str, ...] = (
    FilterStatus.ALL.value,
    FilterStatus.PENDING.value,
    FilterStatus.COMPLETED.value,
)


@ui.component
def FilterBar(
    category: str,
    status: str,
    focus_mode: bool,
    on_category: ChoiceHandler,
    on_status: ChoiceHandler,
    on_focus: Callable[[], None],
) -> ui.Control:
    """筛选栏组件：所有交互都只回调，不自己持有状态。"""
    return ui.Row(
        controls=[
            SegmentedChoice(
                _CATEGORIES,
                selected=category,
                on_change=on_category,
                disabled=focus_mode,
            ),
            ui.VerticalDivider(width=1, opacity=0.6),
            SegmentedChoice(
                tuple((value, STATUS_LABEL[value], None) for value in _STATUSES),
                selected=status,
                on_change=on_status,
                disabled=focus_mode,
            ),
            ui.Container(expand=True),
            _focus_toggle(focus_mode, on_focus),
        ],
        alignment=ui.MainAxisAlignment.START,
        vertical_alignment=ui.CrossAxisAlignment.CENTER,
        spacing=ui.SPACE["3"],
    )


def _focus_toggle(focus_mode: bool, on_focus: Callable[[], None]) -> ui.Control:
    """专注模式：选中用「立即做」的实底 + 配套前景（对比度安全），未选中只留一圈描边；
    两种状态高度一致，切换时整行不跳动。
    """
    do_now = Quadrant.DO_NOW.value
    foreground = QUADRANT_ON[do_now] if focus_mode else QUADRANT_COLOR[do_now]
    return ui.Container(
        content=ui.Row(
            controls=[
                ui.Icon(
                    ui.Icons.CENTER_FOCUS_STRONG,
                    size=ui.ICON_SIZE["sm"],
                    color=foreground,
                ),
                ui.Text(
                    "专注模式",
                    size=ui.FONT_SIZE["small"],
                    weight=ui.FontWeight.W_600 if focus_mode else ui.FontWeight.W_500,
                    color=foreground,
                ),
            ],
            spacing=ui.SPACE["1"] + 2,
            tight=True,
        ),
        height=ui.CONTROL_HEIGHT["sm"],
        padding=ui.Padding.symmetric(horizontal=ui.SPACE["3"]),
        border_radius=ui.RADIUS["md"],
        bgcolor=QUADRANT_FILL[do_now] if focus_mode else None,
        border=None if focus_mode else ui.Border.all(1, QUADRANT_COLOR[do_now]),
        tooltip="仅显示重要且紧急的未完成任务",
        on_click=lambda _: on_focus(),
        ink=True,
        ink_color=ui.overlay(0.12, role=QUADRANT_COLOR[do_now]),
        animate=ui.Animation(ui.DURATION["fast"], ui.AnimationCurve.EASE_OUT),
    )