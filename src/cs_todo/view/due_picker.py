"""截止时刻选择条：小时 / 分钟两个下拉 + 定时 / 全天切换。

放在“选择截止时间”对话框的月历下方，负责把 **哪一刻** 选到分钟级：

* **小时**（00–23）与 **分钟**（00–59）各一个 :class:`ui.SelectBox`，可点选也可
  直接键入筛选；范围由 :data:`~cs_todo.models.due.MINUTES_PER_DAY` 派生，不在
  这里重抄一遍数字。
* **定时 / 全天** 是一对互斥分段：定时 = 日期 + 时刻（新任务的默认形态，截止时间
  至分钟级）；全天 = 只到日期的截止（旧数据与“今天截止”那类语义）。
* 全天时两个下拉整体降灰（``disabled``），已在的值仍可读 —— 切回“定时”时
  原时刻还在，不会丢。

组件不保存任何状态：当前值由调用方（任务表单）传入，变化只通过回调交回。
"""

from __future__ import annotations

from collections.abc import Callable

import ui

from cs_todo.models.due import MINUTES_PER_DAY, MINUTES_PER_HOUR
from cs_todo.view.design import TEXT_SECONDARY
from cs_todo.view.segments import SegmentedChoice

__all__ = [
    "HOUR_OPTIONS",
    "MINUTE_OPTIONS",
    "TIME_BOX_WIDTH",
    "TimeSelector",
    "hour_options",
    "minute_options",
    "picked_int",
]

#: 下拉框宽度：两位数 + 展开箭头 + 左右内边距（cs-ui 1.2 的 ``SelectBox`` 把箭头
#: 交给原生 ``Dropdown`` 自己画，宽度 70 会把「12」裁成一个「1」——真机实测）。
TIME_BOX_WIDTH: int = 84

#: 分段切换的两个逻辑值（显示文案是“定时 / 全天”）。
_TIMED: str = "timed"
_ALL_DAY: str = "all_day"

HOUR_OPTIONS: tuple[str, ...] = tuple(
    f"{hour:02d}" for hour in range(MINUTES_PER_DAY // MINUTES_PER_HOUR)
)
MINUTE_OPTIONS: tuple[str, ...] = tuple(
    f"{minute:02d}" for minute in range(MINUTES_PER_HOUR)
)


def hour_options() -> tuple[str, ...]:
    """小时下拉的候选项：``("00", "01", …, "23")``（显示文本即取值）。"""
    return HOUR_OPTIONS


def minute_options() -> tuple[str, ...]:
    """分钟下拉的候选项：``("00", "01", …, "59")`` —— 每一分钟都选得到。"""
    return MINUTE_OPTIONS


def picked_int(event: ui.ControlEvent, fallback: int) -> int:
    """从下拉事件里取新值并转成整数；读不到或不是数字时退回 ``fallback``。

    ``SelectBox`` 在回调前已把选中 key 写回控件（下拉的 ``value`` 是补零字符串）。
    这里只认它、不做文本解析之外的猜测：非法输入不会把时刻改成越界值。
    任务截止时刻与后台任务的时刻选择共用这一份解析，避免两处各写一份漂移。
    """
    raw = getattr(getattr(event, "control", None), "value", None)
    try:
        return int(str(raw))
    except (TypeError, ValueError):
        return fallback


def _time_box(
    options: tuple[str, ...],
    value: int,
    *,
    disabled: bool,
    on_pick: Callable[[int], None],
) -> ui.Control:
    """一只小时 / 分钟下拉：当前值始终由外部传入（``UI = f(state)``）。"""
    return ui.SelectBox(
        options=list(options),
        value=f"{value:02d}",
        width=TIME_BOX_WIDTH,
        dense=True,
        disabled=disabled,
        on_change=lambda event: on_pick(picked_int(event, value)),
    ).ui()


def TimeSelector(
    hour: int,
    minute: int,
    *,
    all_day: bool,
    on_hour: Callable[[int], None],
    on_minute: Callable[[int], None],
    on_all_day: Callable[[bool], None],
) -> ui.Control:
    """截止时刻选择条：``时间  [09 ▾] : [30 ▾]   [定时 | 全天]``。

    Args:
        hour: 当前小时（0–23）；全天模式下只作显示。
        minute: 当前分钟（0–59）；全天模式下只作显示。
        all_day: 是否只到日期（全天）。
        on_hour: 选中新小时。
        on_minute: 选中新分钟。
        on_all_day: 切换定时 / 全天（``True`` = 全天）。

    Returns:
        可直接放进对话框内容区的控件。
    """
    return ui.Container(
        bgcolor=ui.Colors.SURFACE_CONTAINER_LOW,
        border_radius=ui.RADIUS["md"],
        padding=ui.Padding.symmetric(horizontal=ui.SPACE["3"], vertical=ui.SPACE["2"]),
        content=ui.Row(
            spacing=ui.SPACE["2"],
            vertical_alignment=ui.CrossAxisAlignment.CENTER,
            controls=[
                ui.Icon(ui.Icons.SCHEDULE, size=ui.ICON_SIZE["md"], color=TEXT_SECONDARY),
                ui.Text(
                    "时间",
                    size=ui.FONT_SIZE["small"],
                    color=TEXT_SECONDARY,
                ),
                _time_box(HOUR_OPTIONS, hour, disabled=all_day, on_pick=on_hour),
                ui.Text(
                    ":",
                    size=ui.FONT_SIZE["body"],
                    weight=ui.FontWeight.W_600,
                    color=TEXT_SECONDARY,
                ),
                _time_box(MINUTE_OPTIONS, minute, disabled=all_day, on_pick=on_minute),
                ui.Container(expand=True),
                SegmentedChoice(
                    (
                        (_TIMED, "定时", None),
                        (_ALL_DAY, "全天", None),
                    ),
                    selected=_ALL_DAY if all_day else _TIMED,
                    on_change=lambda value: on_all_day(value == _ALL_DAY),
                ),
            ],
        ),
    )