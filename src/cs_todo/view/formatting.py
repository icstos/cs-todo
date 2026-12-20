"""日期与截止时间的展示：页头"今天"、创建时间，以及截止时间的两套文案。

全部文案都在这里收口，视图只负责上色：同一个"今天 09:30 截止"不会在列表里叫一个
名字、在别处又叫另一个名字。两套规则各有一张可复算的表：

* **只到日期（全天）** —— "逾期 2 天 / 今天截止 / 明天截止 / 12月22日"，与升级前逐字一致；
* **到分钟（定时）** —— "逾期 15 分钟 / 逾期 2 小时 / 今天 09:30 截止 / 明天 09:30 截止 /
  12月22日 09:30"，逾期按"不足 1 小时→分钟、不足 24 小时→小时、再长→天"分三档。

``now`` 可显式传入（默认取 :func:`datetime.now` 的本地 naive 时间），方便测试与复算。
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from cs_todo.models.background import BackgroundJob
from cs_todo.models.constants import (
    INTERVAL_UNIT_LABEL,
    SCHEDULE_KIND_LABEL,
)
from cs_todo.models.enums import ScheduleKind

_WEEKDAYS: tuple[str, ...] = ("一", "二", "三", "四", "五", "六", "日")

__all__ = [
    "format_date_label",
    "format_year_title",
    "format_week_title",
    "format_day_title",
    "format_clock",
    "format_datetime_label",
    "format_due",
    "format_month_title",
    "format_timestamp",
    "format_today",
    "format_weekday",
    "format_duration",
    "format_last_run",
    "format_next_run",
    "format_schedule",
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


def format_clock(moment: time) -> str:
    """时刻的统一写法：``09:30``（24 小时制，补零到两位）。"""
    return f"{moment.hour:02d}:{moment.minute:02d}"


def format_datetime_label(due: date, moment: time | None) -> str:
    """完整截止时间：``2026年12月20日 09:30``；全天（无时刻）时就是 ``2026年12月20日``。

    表单字段、详情对话框与悬停提示共用这一份，避免同一个截止时间在三处各写各的。
    """
    base = format_date_label(due)
    return f"{base} {format_clock(moment)}" if moment is not None else base


def _plain_moment(due: date, moment: time, today: date) -> str:
    """带上时刻的完整截止文案：同年只报月日时刻，跨年才补年份。"""
    if due.year == today.year:
        return f"{due.month}月{due.day}日 {format_clock(moment)}"
    return f"{due.year}年{due.month}月{due.day}日 {format_clock(moment)}"


def _format_date_only(due: date, *, done: bool, today: date) -> tuple[str, str]:
    """只定日期的全天截止：与升级前逐字一致，老数据与新任务的全天选项共用。"""
    delta = (due - today).days
    if done or delta > 1:
        return _plain_date(due, today), "plain"
    if delta < 0:
        return f"逾期 {abs(delta)} 天", "overdue"
    if delta == 0:
        return "今天截止", "today"
    return "明天截止", "soon"


def _format_with_time(
    due: date,
    moment: time,
    *,
    done: bool,
    now: datetime,
) -> tuple[str, str]:
    """定了时刻的截止：按距现在的远近给一句人话。

    规则表（``now`` 为本地 naive 时间，与 ``due_date + due_time`` 同轴）：

    ==========================================  =============  ============
    条件                                        文案            语气
    ==========================================  =============  ============
    已完成                                       完整日期 + 时刻   ``plain``
    已过截点，不足 1 小时                        ``逾期 N 分钟``  ``overdue``
    已过截点，不足 24 小时                       ``逾期 N 小时``  ``overdue``
    已过截点， 24 小时及以上                    ``逾期 N 天``    ``overdue``
    当天还未到点                                ``今天 HH:MM 截止`` ``today``
    次日还未到点                                ``明天 HH:MM 截止`` ``soon``
    更晚（或已完成）                            完整日期 + 时刻   ``plain``
    ==========================================  =============  ============
    """
    if done:
        return _plain_moment(due, moment, now.date()), "plain"

    target = datetime.combine(due, moment)
    if target < now:
        elapsed = (now - target).total_seconds()
        if elapsed < 3600:
            return f"逾期 {max(1, int(elapsed // 60))} 分钟", "overdue"
        if elapsed < 86400:
            return f"逾期 {int(elapsed // 3600)} 小时", "overdue"
        return f"逾期 {int(elapsed // 86400)} 天", "overdue"

    delta = (due - now.date()).days
    if delta == 0:
        return f"今天 {format_clock(moment)} 截止", "today"
    if delta == 1:
        return f"明天 {format_clock(moment)} 截止", "soon"
    return _plain_moment(due, moment, now.date()), "plain"


def format_due(
    due: date,
    moment: time | None = None,
    *,
    done: bool = False,
    now: datetime | None = None,
) -> tuple[str, str]:
    """截止时间的展示文案与语气。

    Args:
        due: 截止日（本地纯日期）。
        moment: 截止时刻（本地墙钟，分钟精度）；``None`` = 只到日期的全天截止。
        done: 任务已完成 —— 已完成的事再喊"逾期"只会制造噪音，一律只报日期（+时刻）。
        now: 本地 naive 当前时间；``None`` 时取 ``datetime.now()``。
            显式传入只为便于测试与复算，业务调用点一律不传。

    Returns:
        ``(文案, 语气)``。语气是 ``overdue`` / ``today`` / ``soon`` / ``plain``，
        具体颜色由视图查 design 里的映射，不在这里写死。
    """
    current = now if now is not None else datetime.now()
    if moment is None:
        return _format_date_only(due, done=done, today=current.date())
    return _format_with_time(due, moment, done=done, now=current)


# --------------------------------------------------------------------------- 后台任务

def format_schedule(job: BackgroundJob) -> str:
    """后台任务调度规则的一句人话：``每 5 分钟`` / ``每天 09:00`` / ``2026年12月20日 09:30``。"""
    try:
        kind = ScheduleKind(job.schedule_kind)
    except ValueError:
        kind = ScheduleKind.INTERVAL
    if kind is ScheduleKind.INTERVAL:
        unit = INTERVAL_UNIT_LABEL.get(job.interval_unit, "分钟")
        return f"每 {max(1, int(job.interval_value or 1))} {unit}"
    if kind is ScheduleKind.DAILY:
        moment = job.daily_time or time(9, 0)
        return f"{SCHEDULE_KIND_LABEL[ScheduleKind.DAILY.value]} {format_clock(moment)}"
    if job.run_at is None:
        return SCHEDULE_KIND_LABEL[ScheduleKind.ONCE.value]
    return f"{SCHEDULE_KIND_LABEL[ScheduleKind.ONCE.value]} {format_datetime_label(job.run_at.date(), job.run_at.time())}"


def format_next_run(moment: datetime | None, *, now: datetime | None = None) -> str:
    """下次触发时刻的展示：``今天 12:34`` / ``明天 09:00`` / ``12月20日 09:30``。"""
    if moment is None:
        return ""
    current = now if now is not None else datetime.now()
    clock = f"{moment.hour:02d}:{moment.minute:02d}"
    if moment.second:
        clock += f":{moment.second:02d}"
    day = moment.date()
    if day == current.date():
        return f"今天 {clock}"
    if day == current.date() + timedelta(days=1):
        return f"明天 {clock}"
    if moment.year == current.year:
        return f"{moment.month}月{moment.day}日 {clock}"
    return f"{moment.year}年{moment.month}月{moment.day}日 {clock}"


def format_last_run(moment: datetime | None, *, now: datetime | None = None) -> str:
    """最近一次运行时刻的贴切说法：``刚刚`` / ``3 分钟前`` / ``今天 09:30``。"""
    if moment is None:
        return ""
    if moment.tzinfo is not None:
        local = moment.astimezone().replace(tzinfo=None)
    else:
        local = moment
    current = now if now is not None else datetime.now()
    elapsed = max(0.0, (current - local).total_seconds())
    if elapsed < 60:
        return "刚刚"
    if elapsed < 3600:
        return f"{int(elapsed // 60)} 分钟前"
    if elapsed < 86400 and local.date() == current.date():
        return f"今天 {local.hour:02d}:{local.minute:02d}"
    if local.year == current.year:
        return f"{local.month}月{local.day}日 {local.hour:02d}:{local.minute:02d}"
    return f"{local.year}年{local.month}月{local.day}日 {local.hour:02d}:{local.minute:02d}"


def format_duration(started_at: datetime, finished_at: datetime) -> str:
    """一次执行耗时：``0.3 秒`` / ``12 秒`` / ``1 分 05 秒``。"""
    seconds = max(0.0, (finished_at - started_at).total_seconds())
    if seconds < 10:
        return f"{seconds:.1f} 秒"
    if seconds < 60:
        return f"{int(seconds)} 秒"
    minutes, remain = divmod(int(seconds), 60)
    return f"{minutes} 分 {remain:02d} 秒"
