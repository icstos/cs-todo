"""日期展示：页头"今天"、任务创建时间与截止日。

三处文案都在这里收口，视图只负责上色：同一个"明天截止"不会在列表里叫一个名字、
在别处又叫另一个名字。
"""
from __future__ import annotations

from datetime import date, datetime, timezone

_WEEKDAYS: tuple[str, ...] = ("一", "二", "三", "四", "五", "六", "日")

__all__ = [
    "format_date_label",
    "format_year_title",
    "format_week_title",
    "format_day_title",
    "format_due",
    "format_month_title",
    "format_timestamp",
    "format_today",
    "format_weekday",
    "is_weekend",
]


def format_today() -> str:
    """返回形如 ``2026/07/17 周四`` 的日期字符串。"""
    now = datetime.now()
    return f"{now.year}/{now.month:02d}/{now.day:02d} 周{_WEEKDAYS[now.weekday()]}"


def format_month_title(first: date) -> str:
    """月历卡片的标题：``2026年12月``。"""
    return f"{first.year}年{first.month}月"


def format_year_title(year: int) -> str:
    """年视图的标题：``2026年``。"""
    return f"{year}年"


def format_week_title(first: date, index: int) -> str:
    """周视图的标题：``2026年12月的第2周`` —— 先说月份，再说第几周。"""
    return f"{first.year}年{first.month}月的第{index}周"


def format_day_title(day: date) -> str:
    """时间轴卡片的标题：``12月13日``；跨年时补上年份。"""
    if day.year == date.today().year:
        return f"{day.month}月{day.day}日"
    return f"{day.year}年{day.month}月{day.day}日"


def format_weekday(day: date) -> str:
    """星期：``周日``；周末取稍重的语气交给视图上色。"""
    return f"周{_WEEKDAYS[day.weekday()]}"


def is_weekend(day: date) -> bool:
    """周六 / 周日。"""
    return day.weekday() >= 5


def format_timestamp(moment: datetime) -> str:
    """创建时间：库里存的是 UTC，这里换成本地时间显示，形如 ``2026/12/13 09:30``。

    老数据可能是不带时区的值（历史版本用 ``datetime.utcnow()`` 写入），一律按
    UTC 解释再换算 —— 不然亚洲时区的用户会看到"创建于 8 小时前"。
    """
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    local = moment.astimezone()
    return (
        f"{local.year}/{local.month:02d}/{local.day:02d} "
        f"{local.hour:02d}:{local.minute:02d}"
    )


def _plain_date(due: date, today: date) -> str:
    """不赶时间时只报日期；跨年才补上年份，免得把徽标撑长。"""
    if due.year == today.year:
        return f"{due.month}月{due.day}日"
    return f"{due.year}年{due.month}月{due.day}日"


def format_date_label(due: date) -> str:
    """完整日期，用在表单里：``2026年12月20日``。"""
    return f"{due.year}年{due.month}月{due.day}日"


def format_due(due: date, *, done: bool = False) -> tuple[str, str]:
    """截止日的展示文案与语气。

    Args:
        due: 截止日（纯日期）。
        done: 任务已完成 —— 已完成的事再喊"逾期"只会制造噪音，一律只报日期。

    Returns:
        ``(文案, 语气)``。语气是 ``overdue`` / ``today`` / ``soon`` / ``plain``，
        具体颜色由视图查 design 里的映射，不在这里写死。
    """
    today = date.today()
    delta = (due - today).days

    if done or delta > 1:
        return _plain_date(due, today), "plain"
    if delta < 0:
        return f"逾期 {abs(delta)} 天", "overdue"
    if delta == 0:
        return "今天截止", "today"
    return "明天截止", "soon"
