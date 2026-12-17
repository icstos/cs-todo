"""日历投影：每条任务落在**哪一天、哪个时刻**。

日历回答清单答不出的问题 —— "哪天有什么事"。所以每个条目先要找到一个锚点，
只有两种可用的锚点：

* **已完成** —— 用 ``completed_at`` 换算成本地日期与时刻。它记的是"这件事哪天做完的"，
  于是历史会自己排成一条时间线，绿色条目落在它真实的分钟上。
* **未完成** —— 用截止时间。定了时刻（``due_time``）的任务落在那个真实时刻上，一步不挪；
  只定了日期（``due_time`` 为空）的任务退回到一个**大致时刻**：按象限的紧迫程度分档
  （立即做 09:00、委托做 10:30、计划做 14:00、稍后做 16:00）。这不是精确排期，只是让
  一天有个自然的形状 —— 越急的越靠前，同档的并排在同一行。

"精确时刻"的条目（已完成 + 定了时分的待办）位置由用户/历史说了算，错开规则只拿它们
当路障绕开，不会挪动它们；旧的"只到日期"数据依然走大致时刻，行为与从前一致。

两个锚点都没有的任务（没截止日、也没做完）不进日历：它不属于任何一天，硬塞给
"今天"只会让日历说假话。视图把这类任务数出来，在页脚轻声提一句。

时区：库里存 UTC，这里一律换算成本地时间 —— 日历按用户的一天划分，不按 UTC 的一天。

全部是纯函数，只吃 :class:`~cs_todo.models.task.Task` 列表：脱离会话即可断言，
视图与视图模型都不必自己算日期。
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from enum import StrEnum

from cs_todo.models.due import due_moment
from cs_todo.models.enums import TaskStatus
from cs_todo.models.quadrant import QUADRANT_ORDER, Quadrant
from cs_todo.models.task import Task

__all__ = [
    "AgendaEntry",
    "AgendaRow",
    "CalendarDay",
    "DayCell",
    "DayLoad",
    "EntryKind",
    "WEEKDAY_LABELS",
    "approximate_at",
    "day_view",
    "entries_on",
    "entry_of",
    "month_of_week",
    "month_weeks",
    "shift_month",
    "unscheduled_count",
    "YearMonth",
    "week_days",
    "week_index",
    "week_start",
    "year_months",
]

#: 周一开头的星期缩写：桌面日历的通行排法，也和 ``format_today`` 的"周X"一致。
WEEKDAY_LABELS: tuple[str, ...] = ("一", "二", "三", "四", "五", "六", "日")

#: 一天的时间窗：默认铺 08:00–18:00 的白班骨架，有更早/更晚的条目时自动扩边。
DEFAULT_WINDOW: tuple[int, int] = (8, 18)

#: 同一时段里的条目按这个间隔错开，免得七件事全挤在同一行。
#: 30 分钟一档、最多错开 4 小时：再多的条目宁可共用最后一个时刻，也不把一天排到深夜。
SPREAD_MINUTES: int = 30
SPREAD_MAX_STEPS: int = 8

#: 未完成任务的"大致时刻"：象限越急，越靠前。所有取值都是整点或半点 ——
#: 一眼就知道这是估的时段，不是精确排期。
APPROX_TIME: dict[str, tuple[int, int]] = {
    Quadrant.DO_NOW.value: (9, 0),
    Quadrant.DELEGATE.value: (10, 30),
    Quadrant.SCHEDULE.value: (14, 0),
    Quadrant.LATER.value: (16, 0),
}

_QUADRANT_RANK: dict[str, int] = {
    quadrant.value: index for index, quadrant in enumerate(QUADRANT_ORDER)
}


class EntryKind(StrEnum):
    """条目为什么出现在这一天。"""

    DONE = "done"
    """已完成：锚点是完成时刻。"""

    DUE = "due"
    """未完成：锚点是截止日（配一个大致时刻）。"""


@dataclass(frozen=True, slots=True)
class AgendaEntry:
    """日历上的一条：任务 + 它落在哪一刻 + 为什么落在那。"""

    task: Task
    at: datetime
    """本地时间（不带时区）；只用来读日期与时分。"""

    kind: EntryKind

    @property
    def day(self) -> date:
        """条目属于哪一天。"""
        return self.at.date()

    @property
    def hour(self) -> int:
        """整点（0–23）。"""
        return self.at.hour

    @property
    def minute(self) -> int:
        """分钟。"""
        return self.at.minute

    @property
    def clock(self) -> str:
        """时间轴与任务条上显示的时刻，形如 ``09:30``。"""
        return f"{self.at.hour:02d}:{self.at.minute:02d}"

    @property
    def is_done(self) -> bool:
        """是否已完成 —— 视图据此上绿色、加删除线。"""
        return self.kind is EntryKind.DONE

    @property
    def exact(self) -> bool:
        """时刻是否精确：已完成（真实完成时刻）与定了时分的待办都算精确。

        精确条目在排时间轴时位置不变；只有"只定日期"的待办才参与 30 分钟错开。
        由任务字段现算，不单独存 —— 不会出现"标记精确、任务却没时刻"的分叉。
        """
        return self.kind is EntryKind.DONE or self.task.due_time is not None


@dataclass(frozen=True, slots=True)
class AgendaRow:
    """时间轴上的一行：一个整点 + 落在这一小时里的条目。"""

    hour: int
    entries: tuple[AgendaEntry, ...]

    @property
    def label(self) -> str:
        """行首的整点标签，``09:00``。"""
        return f"{self.hour:02d}:00"

    @property
    def filled(self) -> bool:
        """这一行有没有内容；空行只画一条淡淡的基线。"""
        return bool(self.entries)


@dataclass(frozen=True, slots=True)
class CalendarDay:
    """一天的完整投影：时间轴 + 计数。"""

    day: date
    rows: tuple[AgendaRow, ...]
    pending: int
    done: int

    @property
    def empty(self) -> bool:
        """这一天有没有任何条目。

        注意不能看 ``rows``：时间轴本身是结构（没有条目也有整点行），
        所以"空"要数条目，不能数行。
        """
        return self.total == 0

    @property
    def total(self) -> int:
        """条目总数。"""
        return self.pending + self.done


@dataclass(frozen=True, slots=True)
class DayCell:
    """月历里的一格：那天有哪些条目，按时刻排好。

    单元格直接就是这一天的"简易日程"：任务条按时刻从上往下排（定时的就是真实时刻，
    只定日期的用大致时刻），所以点开日历不用再切到某一天 —— 一个月的形状和每一天的
    内容在同一屏里。
    """

    day: date
    entries: tuple[AgendaEntry, ...] = ()

    @property
    def done(self) -> int:
        """这一天已完成几条。"""
        return sum(1 for entry in self.entries if entry.is_done)

    @property
    def pending(self) -> int:
        """这一天还剩几条。"""
        return sum(1 for entry in self.entries if not entry.is_done)

    @property
    def total(self) -> int:
        """这一天共几条。"""
        return len(self.entries)


def _local(moment: datetime) -> datetime:
    """UTC → 本地时间；老数据里没带时区的值按 UTC 解释。"""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone().replace(tzinfo=None)


def approximate_at(due: date, quadrant: Quadrant) -> datetime:
    """只定了日期（没有时刻）的未完成任务：截止日 + 按象限分档的大致时段。

    Args:
        due: 截止日。
        quadrant: 任务所在象限，决定落在哪个时段。

    Returns:
        本地时间（不带时区）。同日同象限的条目会落在同一行，并排显示。
    """
    hour, minute = APPROX_TIME[quadrant.value]
    return datetime.combine(due, time(hour, minute))


def entry_of(task: Task) -> AgendaEntry | None:
    """一条任务在日历上的位置；两个锚点都没有时返回 ``None``。

    已完成优先：一件做完的事，它"发生"在完成的那一刻，而不是原定的截止日。
    未完成的落在截止日；定了时分的落在那个精确时刻，只定日期的配一个大致时段。
    """
    if task.status == TaskStatus.COMPLETED.value and task.completed_at is not None:
        return AgendaEntry(task, _local(task.completed_at), EntryKind.DONE)
    if task.due_date is not None:
        moment = due_moment(task)
        if moment is not None:
            return AgendaEntry(task, moment, EntryKind.DUE)
        return AgendaEntry(task, approximate_at(task.due_date, task.quadrant), EntryKind.DUE)
    return None


def _order(entry: AgendaEntry) -> tuple[int, int, int, str]:
    """时间轴内的排序：先按时刻，同一刻待办在前，再按轻重，最后按标题。"""
    return (
        entry.hour,
        entry.minute,
        entry.is_done,
        _QUADRANT_RANK[entry.task.quadrant.value],
        entry.task.title,
    )


def _spread(entries: Sequence[AgendaEntry]) -> list[AgendaEntry]:
    """把只定日期（没有时刻）的待办按顺序错开 30 分钟，让一天读起来像一条日程。

    只挪"大致时刻"的条目：已完成的事有真实时刻，用户明确定了时分的待办也落在
    真实时刻（09:30 就是 09:30），它们一步不动，只当路障。同一象限里的先后沿用
    用户拖出来的顺序（``sort_order``），所以日历上的次序和清单里看到的一致。

    Args:
        entries: 当天的全部条目（顺序未定）。

    Returns:
        新的条目列表：大致时刻的待办已错开，精确条目原样。
    """
    groups: dict[tuple[int, int], list[AgendaEntry]] = {}
    for entry in entries:
        if not entry.exact:
            groups.setdefault((entry.hour, entry.minute), []).append(entry)

    spread: dict[int, AgendaEntry] = {}
    for bucket in groups.values():
        bucket.sort(key=lambda item: (item.task.sort_order, item.task.title))
        for index, entry in enumerate(bucket):
            steps = min(index, SPREAD_MAX_STEPS)
            if steps:
                spread[entry.task.id or 0] = replace(
                    entry, at=entry.at + timedelta(minutes=SPREAD_MINUTES * steps)
                )

    moved = [spread.get(entry.task.id or 0, entry) for entry in entries]

    # 不同象限的时段可能撞在同一刻（例如"委托做"的 10:30 与"立即做"错开到 10:30）。
    # 撞了就往后挪 15 分钟 —— 待办之间永远不会精确重叠，读起来才是一条日程。
    # 精确时刻的待办（用户明说的 09:30）原地不动，只记下"这些时刻已被占用"。
    pending = sorted(
        (entry for entry in moved if not entry.is_done),
        key=lambda item: (item.at, item.task.sort_order, item.task.title),
    )
    exact_times = {entry.at for entry in pending if entry.exact}
    used: datetime | None = None
    settled: dict[int, AgendaEntry] = {}
    for entry in pending:
        if entry.exact:
            continue
        at = entry.at if used is None or entry.at > used else used + timedelta(minutes=15)
        limit = datetime.combine(entry.day, time(23, 45))
        while at in exact_times and at < limit:
            at += timedelta(minutes=15)
        # 兜底：再怎么错开也不许跨过午夜 —— 条目一旦换了日期，就不属于这一天了。
        at = min(at, limit)
        settled[entry.task.id or 0] = replace(entry, at=at) if at != entry.at else entry
        used = at

    return [settled.get(entry.task.id or 0, entry) for entry in moved]


def entries_on(tasks: Sequence[Task], day: date) -> tuple[AgendaEntry, ...]:
    """某一天的全部条目，已排好序（待办先按大致时段错开）。"""
    picked = [
        entry
        for task in tasks
        if (entry := entry_of(task)) is not None and entry.day == day
    ]
    picked = _spread(picked)
    picked.sort(key=_order)
    return tuple(picked)


def day_view(
    tasks: Sequence[Task],
    day: date,
    *,
    window: tuple[int, int] = DEFAULT_WINDOW,
) -> CalendarDay:
    """把某一天摊成时间轴。

    时间窗默认 08:00–18:00；当天的条目更早或更晚时自动扩边，条目永远不会被裁掉。
    窗口内没有条目的整点也保留一行 —— 时间轴是"结构"，空行让一天的形状读得出来。
    """
    entries = entries_on(tasks, day)
    start, end = window
    if entries:
        start = min(start, entries[0].hour)
        end = max(end, entries[-1].hour)

    buckets: dict[int, list[AgendaEntry]] = {hour: [] for hour in range(start, end + 1)}
    for entry in entries:
        buckets.setdefault(entry.hour, []).append(entry)

    rows = tuple(
        AgendaRow(hour, tuple(buckets.get(hour, ())))
        for hour in range(start, max(end, max(buckets)) + 1)
    )
    return CalendarDay(
        day=day,
        rows=rows,
        pending=sum(1 for entry in entries if not entry.is_done),
        done=sum(1 for entry in entries if entry.is_done),
    )


def _same_month(day: date, first: date) -> bool:
    """是不是同一个月的日子。"""
    return (day.year, day.month) == (first.year, first.month)


def _cells(tasks: Sequence[Task]) -> dict[date, list[AgendaEntry]]:
    """一次遍历：把每条任务按锚点日归堆。

    月、周、年三种视图都从这里取数据 —— 一个月的形状、一周的日程、一年的热力，
    回答的都是同一件事："这一天有几条、分别是什么"。
    """
    buckets: dict[date, list[AgendaEntry]] = {}
    for task in tasks:
        entry = entry_of(task)
        if entry is not None:
            buckets.setdefault(entry.day, []).append(entry)
    return buckets


def _cell(day: date, entries: Sequence[AgendaEntry]) -> DayCell:
    """把一天的条目错开、排序后装进格子。"""
    return DayCell(day, tuple(sorted(_spread(entries), key=_order)))


def month_days(tasks: Sequence[Task], first: date) -> tuple[DayCell, ...]:
    """当月的每一天：只返回**有内容**的那几天，顺序按日期。

    Args:
        tasks: 全部任务。
        first: 当月 1 号。
    """
    buckets = _cells(tasks)
    return tuple(
        _cell(day, buckets[day])
        for day in sorted(buckets)
        if _same_month(day, first)
    )


def month_weeks(first: date) -> tuple[tuple[date, ...], ...]:
    """月历网格：周一开头，固定 6 行 × 7 列。

    固定行数是刻意的：翻月时网格高度不变，整个页面不会跳一下。
    """
    lead = first.weekday()  # 0 = 周一
    start = first - timedelta(days=lead)
    return tuple(
        tuple(start + timedelta(days=week * 7 + offset) for offset in range(7))
        for week in range(6)
    )


def week_start(day: date) -> date:
    """``day`` 所在那一周的周一。"""
    return day - timedelta(days=day.weekday())


def month_of_week(monday: date) -> date:
    """这一周算哪个月：取周四所在的月（ISO 的同一套规则）。

    跨月的那一周只归属一个月，标题才说得清 —— "12月第1周"（11月30日–12月6日）
    而不是两边都算一遍。
    """
    return (monday + timedelta(days=3)).replace(day=1)


def week_index(monday: date) -> int:
    """这一周是它所属月份的第几周，从 1 起。"""
    return (monday - week_start(month_of_week(monday))).days // 7 + 1


def week_days(tasks: Sequence[Task], monday: date) -> tuple[DayCell, ...]:
    """周视图的七列：周一 → 周日，没有内容的日子也给一个空格子。

    Args:
        tasks: 全部任务。
        monday: 这一周的周一。
    """
    buckets = _cells(tasks)
    return tuple(
        _cell(monday + timedelta(days=offset), buckets.get(monday + timedelta(days=offset), ()))
        for offset in range(7)
    )


@dataclass(frozen=True, slots=True)
class DayLoad:
    """年视图里的一格：这一天有几条任务，以及它该画多深。

    ``level`` 由当年的峰值归一而来（0–4 档）：同一个屏幕里，深浅可以互相比较，
    而不是每个月各自归一 —— 那样 2 月和 12 月的同样深浅会表示完全不同的强度。
    """

    day: date
    total: int
    level: int

    @property
    def empty(self) -> bool:
        """这一天没有任务。"""
        return self.total == 0


@dataclass(frozen=True, slots=True)
class YearMonth:
    """年视图里的一块小月历：6 行 × 7 列，格子在月外时为 ``None``。"""

    month: date
    weeks: tuple[tuple[DayLoad | None, ...], ...]
    total: int


def _load_level(total: int, peak: int) -> int:
    """数量 → 深浅档位：0 条最浅，峰值最深，其余按比例落进 1–4 档。"""
    if total <= 0:
        return 0
    if peak <= 1:
        return 4
    return 1 + min(3, int(3 * (total - 1) / (peak - 1)))


def year_months(tasks: Sequence[Task], year: int) -> tuple[YearMonth, ...]:
    """年视图的十二个月：每月一张 6×7 的"任务密度"小格。

    Args:
        tasks: 全部任务。
        year: 要看的那一年。
    """
    counts: dict[date, int] = {}
    for task in tasks:
        entry = entry_of(task)
        if entry is not None and entry.day.year == year:
            counts[entry.day] = counts.get(entry.day, 0) + 1

    peak = max(counts.values(), default=0)
    months: list[YearMonth] = []
    for month in range(1, 13):
        first = date(year, month, 1)
        weeks = tuple(
            tuple(
                DayLoad(day, counts.get(day, 0), _load_level(counts.get(day, 0), peak))
                if day.year == year and day.month == month
                else None
                for day in week
            )
            for week in month_weeks(first)
        )
        months.append(
            YearMonth(
                month=first,
                weeks=weeks,
                total=sum(
                    load.total
                    for week in weeks
                    for load in week
                    if load is not None
                ),
            )
        )
    return tuple(months)


def shift_month(first: date, delta: int) -> date:
    """把当月 1 号按 ``delta`` 个月平移，返回新月 1 号。"""
    total = (first.year * 12 + first.month - 1) + delta
    return date(total // 12, total % 12 + 1, 1)


def unscheduled_count(tasks: Sequence[Task]) -> int:
    """既没截止日、也没做完的任务数 —— 它们不属于任何一天。"""
    return sum(
        1
        for task in tasks
        if task.status != TaskStatus.COMPLETED.value and task.due_date is None
    )