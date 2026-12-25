"""任务管理左侧子菜单列：今日任务 / 日历 / 后台任务。

与 cs-project-management 的侧栏同构：顶部一行纯文字标识（无 logo / 副标题 /
搜索），下面是一行式的菜单项，选中态是"淡主色底 + 左侧强调竖条"。几何量全部
取自 :mod:`cs_todo.view.design` 中与 cs-pm / cstos 对齐的常量。

两个刻意的选择：

* **菜单数据由纯函数 :func:`menu_items` 生成**，脱离 Flet 会话即可断言顺序、
  图标与选中态，Agent 可查可复算；
* **每行是独立组件**，hover 状态挂在行自己身上，划过一行只重绘这一行，
  不重建整列（与 cs-pm / cstos 的行组件同一策略）。未选中时留一条透明的
  等宽竖条，切换选中时文字不会左右跳动。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import ui
from ui.core.events import truthy

from cs_todo.models.enums import Section
from cs_todo.view import design as T

__all__ = ["SIDE_TITLE", "NavItem", "Sidebar", "menu_items"]

SIDE_TITLE = "任务管理"
"""侧栏顶部标识：只需一行标题。"""

#: 菜单项定义：分区、图标、选中态图标、标签。
_NAV: tuple[tuple[Section, str, str, str], ...] = (
    (Section.TODAY, ui.Icons.TODAY, ui.Icons.CHECK_CIRCLE, "今日任务"),
    (Section.CALENDAR, ui.Icons.CALENDAR_MONTH_OUTLINED, ui.Icons.CALENDAR_MONTH, "日历"),
    (Section.BACKGROUND, ui.Icons.HOURGLASS_TOP, ui.Icons.CLOUD_QUEUE, "后台任务"),
)


@dataclass(frozen=True, slots=True)
class NavItem:
    """侧栏一行的纯数据：键、文字、图标。脱离 Flet 会话可断言。"""

    key: str
    text: str
    icon: str


def menu_items(current: Section) -> list[NavItem]:
    """把分区定义翻译成侧栏行数据；选中项使用填充态图标。

    Args:
        current: 当前选中的分区。

    Returns:
        侧栏行数据列表，顺序固定为「今日任务、日历、后台任务」。
    """
    return [
        NavItem(
            key=section.value,
            text=label,
            icon=selected_icon if section is current else icon,
        )
        for section, icon, selected_icon, label in _NAV
    ]


@ui.component
def _sidebar_row(
    *, item: NavItem, selected: bool, on_select: Callable[[], None]
) -> ui.Control:
    """通讯录式菜单行：图标 + 单行文字，选中淡底 + 左侧强调竖条。"""
    hovered, set_hovered = ui.use_state(False)

    if selected:
        bgcolor = ui.accent_soft("primary")
        bar_color = ui.accent_text("primary")
        label_color = ui.accent_text("primary")
        weight = ui.FontWeight.W_600
    elif hovered:
        bgcolor = ui.overlay(0.05)
        bar_color = ui.Colors.TRANSPARENT
        label_color = T.TEXT_SECONDARY
        weight = ui.FontWeight.W_500
    else:
        bgcolor = None
        bar_color = ui.Colors.TRANSPARENT
        label_color = T.TEXT_SECONDARY
        weight = ui.FontWeight.W_500

    left, right, top, bottom = T.SIDEBAR_ROW_PADDING
    return ui.Container(
        bgcolor=bgcolor,
        border=ui.Border.only(
            left=ui.BorderSide(T.SIDEBAR_SELECTED_BAR, bar_color)
        ),
        padding=ui.Padding.only(
            left=left - T.SIDEBAR_SELECTED_BAR, right=right, top=top, bottom=bottom
        ),
        on_click=lambda _: on_select(),
        on_hover=lambda event: set_hovered(truthy(event.data)),
        content=ui.Row(
            spacing=ui.SPACE["2"],
            vertical_alignment=ui.CrossAxisAlignment.CENTER,
            controls=[
                ui.Icon(item.icon, size=ui.ICON_SIZE["md"], color=label_color),
                ui.Text(
                    item.text,
                    size=ui.FONT_SIZE["body"],
                    weight=weight,
                    color=label_color,
                    max_lines=1,
                    overflow=ui.TextOverflow.ELLIPSIS,
                    expand=True,
                ),
            ],
        ),
    )


@ui.component
def Sidebar(
    *, section: Section, on_select: Callable[[Section], None]
) -> ui.Control:
    """侧栏：顶部标识 + 两项子菜单，底部留白由外层拉伸承担。"""
    left, right, top, bottom = T.SIDEBAR_HEADER_PADDING
    return ui.Container(
        width=T.SIDEBAR_WIDTH,
        bgcolor=ui.Colors.SURFACE,
        border=ui.Border.only(
            right=ui.BorderSide(1, ui.Colors.OUTLINE_VARIANT)
        ),
        content=ui.Column(
            expand=True,
            spacing=0,
            controls=[
                ui.Container(
                    padding=ui.Padding.only(
                        left=left, right=right, top=top, bottom=bottom
                    ),
                    content=ui.Text(
                        SIDE_TITLE,
                        size=T.SIDEBAR_TITLE_SIZE,
                        weight=ui.FontWeight.W_700,
                        color=T.TEXT_PRIMARY,
                        max_lines=1,
                        overflow=ui.TextOverflow.ELLIPSIS,
                    ),
                ),
                *[
                    _sidebar_row(
                        key=item.key,
                        item=item,
                        selected=item.key == section.value,
                        on_select=lambda key=item.key: on_select(Section(key)),
                    )
                    for item in menu_items(section)
                ],
                ui.Container(expand=True),
            ],
        ),
    )
