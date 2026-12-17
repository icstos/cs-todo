"""截止时刻：从「到期是哪一天」到「到期是哪一刻」的唯一规则出口。

截止时间由两部分组成：

* ``due_date`` —— 本地日历日（纯日期，不带时区）；
* ``due_time`` —— 当天的**本地墙钟时刻**，精确到分钟；``None`` = 只到日期的
  「全天」截止（老数据与刻意不设时刻的任务都落在这里）。

为什么是「日期 + 可选时刻」而不是一个 UTC 时间戳：待办的"什么时候到期"回答的是
用户日历上的那一格、那一个钟点。把它换算成 UTC 时间点，跨时区或调系统时区时
"周五 18:00 截止"会悄悄滑到周四或周六。两个字段都是本地值，读写两端都不做换算
—— 与 ``completed_at``（那一刻的真实瞬间，按 UTC 存）是两种性质，刻意分开。

时区约定：本模块所有 ``now`` 都是**本地 naive** 时间（``datetime.now()`` 的形态）。
函数全部是纯函数、``now`` 可显式注入，因此规则表可以脱离界面与会话逐条复算。
"""
from __future__ import annotations

from datetime import date, datetime, time

from cs_todo.models.enums import TaskStatus
from cs_todo.models.task import Task

__all__ = [
    "MINUTES_PER_DAY",
    "MINUTES_PER_HOUR",
    "default_due_time",
    "due_moment",
    "is_overdue",
    "minute_floor",
]

#: 一小时的分钟数：分钟下拉的取值上限（00–59）。
MINUTES_PER_HOUR: int = 60

#: 一天的分钟数：小时下拉的取值上限（00–23）由它派生。
MINUTES_PER_DAY: int = 24 * MINUTES_PER_HOUR


def minute_floor(moment: time | None) -> time | None:
    """把一个时刻规整到分钟精度：秒与微秒清零，``None`` 原样返回。

    「至分钟级」是写入契约：库里永远只存 ``HH:MM:00``，不会出现"看着 09:30、
    值是 09:30:47"的隐性偏差。
    """
    if moment is None:
        return None
    return moment.replace(second=0, microsecond=0)


def default_due_time(now: datetime) -> time:
    """新建截止时间时的默认时刻：下一个整点。

    这样随手点"今天"时，默认值总是落在未来 —— 若固定成 18:00，晚上八点新建
    一条「今天截止」会当场显示逾期，那是界面在说假话。23 点之后落在 23:59，
    不把默认值推到第二天（日期是用户自己选的，不该被悄悄改掉）。

    Args:
        now: 本地 naive 当前时间。

    Returns:
        默认的本地时刻（分钟精度）。
    """
    if now.hour >= 23:
        return time(23, 59)
    return time(now.hour + 1, 0)



def due_moment(task: Task) -> datetime | None:
    """任务精确的截止时刻（本地 naive）；只到日期或没有截止日时返回 ``None``。

    返回的 ``datetime`` 专门用来比较先后与排时间轴：没有时区换算，因为
    ``due_date`` 与 ``due_time`` 本就是用户本地日历上的读数。
    """
    if task.due_date is None or task.due_time is None:
        return None
    return datetime.combine(task.due_date, task.due_time)


def is_overdue(task: Task, *, now: datetime | None = None) -> bool:
    """任务是否已经过了截止时间。

    规则只有一条、对两种截止形态统一：

    * 定了时刻（``due_time`` 有值）—— 当前时间已经过了那个时刻；
    * 只定日期（``due_time`` 为 ``None``）—— 今天已经晚于截止日（截止日当天不算逾期）。

    已完成的任务一律不算逾期：做完的事再喊"逾期"只是噪音。

    Args:
        task: 被检查的任务。
        now: 本地 naive 当前时间；``None`` 时取 ``datetime.now()``（便于测试注入）。

    Returns:
        ``True`` 表示未完成且已过截止。
    """
    if task.status == TaskStatus.COMPLETED.value or task.due_date is None:
        return False
    current = now if now is not None else datetime.now()
    moment = due_moment(task)
    if moment is not None:
        return moment < current
    return task.due_date < current.date()