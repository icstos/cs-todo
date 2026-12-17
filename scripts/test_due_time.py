"""截止时间（日期 + 到分钟的时刻）规则自检：纯函数断言 + 存储往返。

不启动窗口、不连真实数据库（用临时文件），几十毫秒跑完，退出码即结论：

* ``0`` —— 全部断言通过；
* ``1`` —— 有断言失败，逐条打印「期望 / 实际」。

覆盖三件事，对应实现里的三处唯一出口：

1. :mod:`cs_todo.models.due` —— 默认时刻、分钟规整、逾期判定；
2. :mod:`cs_todo.view.formatting` —— 只到日期 / 到分钟两套展示规则表；
3. :mod:`cs_todo.models.agenda` —— 精确时刻原地落位、只定日期才错开；
4. ``SqliteTaskRepository`` + ``TaskServiceImpl`` —— 旧库补列与写入契约。

运行：``python scripts/test_due_time.py``
"""
from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from sqlmodel import create_engine  # noqa: E402

from cs_todo.infra import sqlite  # noqa: E402
from cs_todo.infra.sqlite import SqliteTaskRepository  # noqa: E402
from cs_todo.models.agenda import entries_on, entry_of, unscheduled_count  # noqa: E402
from cs_todo.models.due import (  # noqa: E402
    default_due_time,
    due_moment,
    is_overdue,
    minute_floor,
)
from cs_todo.models.state import TaskChanges, TaskDraft  # noqa: E402
from cs_todo.models.task import Task  # noqa: E402
from cs_todo.service.task_service import TaskServiceImpl  # noqa: E402
from cs_todo.view.formatting import (  # noqa: E402
    format_clock,
    format_datetime_label,
    format_due,
)

_FAILED: list[str] = []
_PASSED: int = 0


def check(label: str, got: object, want: object) -> None:
    """一条断言：通过就计数，失败就记下「期望 / 实际」继续跑完剩余的。"""
    global _PASSED
    if got == want:
        _PASSED += 1
    else:
        _FAILED.append(f"{label}: 期望 {want!r}，实际 {got!r}")


def task(
    task_id: int,
    title: str,
    *,
    due: date | None = None,
    at: time | None = None,
    importance: str = "high",
    urgency: str = "low",
    status: str = "pending",
    sort_order: int = 0,
) -> Task:
    """造一条最小任务：只填断言关心的字段，其余走模型默认值。"""
    return Task(
        id=task_id,
        title=title,
        due_date=due,
        due_time=at,
        importance=importance,
        urgency=urgency,
        status=status,
        sort_order=sort_order,
    )


def test_default_and_floor() -> None:
    """默认时刻 = 下一个整点；23 点后落在 23:59；时刻只留到分钟。"""
    check("08:00 的默认时刻", default_due_time(datetime(2026, 12, 17, 8, 0)), time(9, 0))
    check("20:37 的默认时刻", default_due_time(datetime(2026, 12, 17, 20, 37)), time(21, 0))
    check("23:00 的默认时刻", default_due_time(datetime(2026, 12, 17, 23, 0)), time(23, 59))
    check("23:59 的默认时刻", default_due_time(datetime(2026, 12, 17, 23, 59)), time(23, 59))
    check("秒与微秒清零", minute_floor(time(9, 30, 45, 123)), time(9, 30))
    check("None 原样", minute_floor(None), None)
    check("时刻写法", format_clock(time(9, 5)), "09:05")
    check("完整日期+时刻", format_datetime_label(date(2026, 12, 20), time(9, 30)), "2026年12月20日 09:30")
    check("全天只写日期", format_datetime_label(date(2026, 12, 20), None), "2026年12月20日")


def test_date_only_wording() -> None:
    """只到日期的旧规则：与升级前逐字一致。"""
    now = datetime(2026, 12, 20, 12, 0)
    check("全天-逾期", format_due(date(2026, 12, 15), None, now=now), ("逾期 5 天", "overdue"))
    check("全天-今天", format_due(date(2026, 12, 20), None, now=now), ("今天截止", "today"))
    check("全天-明天", format_due(date(2026, 12, 21), None, now=now), ("明天截止", "soon"))
    check("全天-更晚", format_due(date(2026, 12, 22), None, now=now), ("12月22日", "plain"))
    check("全天-跨年", format_due(date(2027, 1, 5), None, now=now), ("2027年1月5日", "plain"))
    check("全天-已完成", format_due(date(2026, 12, 15), None, done=True, now=now), ("12月15日", "plain"))


def test_timed_wording() -> None:
    """到分钟的规则表：逾期分三档，今天 / 明天带时刻，其余报日期+时刻。"""
    day = date(2026, 12, 20)
    at = time(9, 30)
    check("定时-今天还没到点", format_due(day, at, now=datetime(2026, 12, 20, 8, 0)), ("今天 09:30 截止", "today"))
    check("定时-恰好到点不算逾期", format_due(day, at, now=datetime(2026, 12, 20, 9, 30)), ("今天 09:30 截止", "today"))
    check("定时-逾期 1 分钟", format_due(day, at, now=datetime(2026, 12, 20, 9, 31)), ("逾期 1 分钟", "overdue"))
    check("定时-逾期 5 分钟", format_due(day, at, now=datetime(2026, 12, 20, 9, 35)), ("逾期 5 分钟", "overdue"))
    check("定时-逾期 59 分钟", format_due(day, at, now=datetime(2026, 12, 20, 10, 29)), ("逾期 59 分钟", "overdue"))
    check("定时-逾期 1 小时", format_due(day, at, now=datetime(2026, 12, 20, 10, 30)), ("逾期 1 小时", "overdue"))
    check("定时-逾期不足一天按小时", format_due(day, at, now=datetime(2026, 12, 21, 8, 29)), ("逾期 22 小时", "overdue"))
    check("定时-逾期 1 天", format_due(day, at, now=datetime(2026, 12, 21, 9, 30)), ("逾期 1 天", "overdue"))
    check("定时-逾期 3 天", format_due(day, at, now=datetime(2026, 12, 23, 12, 0)), ("逾期 3 天", "overdue"))
    check("定时-明天", format_due(date(2026, 12, 21), at, now=datetime(2026, 12, 20, 20, 0)), ("明天 09:30 截止", "soon"))
    check("定时-更晚", format_due(date(2026, 12, 22), at, now=datetime(2026, 12, 20, 8, 0)), ("12月22日 09:30", "plain"))
    check("定时-跨年", format_due(date(2027, 1, 5), at, now=datetime(2026, 12, 20, 8, 0)), ("2027年1月5日 09:30", "plain"))
    check("定时-已完成", format_due(day, at, done=True, now=datetime(2026, 12, 21, 8, 0)), ("12月20日 09:30", "plain"))


def test_overdue_rule() -> None:
    """逾期判定：定时比时刻（严格小于），全天比日期（当天不算）。"""
    timed = task(1, "定时", due=date(2026, 12, 20), at=time(9, 30))
    check("定时-09:29 未逾期", is_overdue(timed, now=datetime(2026, 12, 20, 9, 29)), False)
    check("定时-09:30 恰好未逾期", is_overdue(timed, now=datetime(2026, 12, 20, 9, 30)), False)
    check("定时-09:31 逾期", is_overdue(timed, now=datetime(2026, 12, 20, 9, 31)), True)
    check("定时-精确时刻", due_moment(timed), datetime(2026, 12, 20, 9, 30))

    allday = task(2, "全天", due=date(2026, 12, 20))
    check("全天-当天 23:59 未逾期", is_overdue(allday, now=datetime(2026, 12, 20, 23, 59)), False)
    check("全天-次日 00:00 逾期", is_overdue(allday, now=datetime(2026, 12, 21, 0, 0)), True)
    check("全天-没有精确时刻", due_moment(allday), None)

    done = task(3, "已做完", due=date(2026, 12, 1), at=time(9, 0), status="completed")
    check("已完成不算逾期", is_overdue(done, now=datetime(2026, 12, 20, 12, 0)), False)
    check("不限期不算逾期", is_overdue(task(4, "不限期"), now=datetime(2026, 12, 20, 12, 0)), False)


def test_agenda_placement() -> None:
    """日历落位：定时在真实时刻不动，只定日期才按象限错开并绕开精确时刻。"""
    day = date(2026, 12, 20)
    timed = task(1, "定时 09:30", due=day, at=time(9, 30))
    entry = entry_of(timed)
    assert entry is not None
    check("定时条目落在 09:30", entry.clock, "09:30")
    check("定时条目是精确时刻", entry.exact, True)

    allday = task(2, "全天-立即做", due=day, importance="high", urgency="high")
    entry = entry_of(allday)
    assert entry is not None
    check("只定日期按象限给大致时刻", entry.clock, "09:00")
    check("只定日期不是精确时刻", entry.exact, False)

    legacy = [
        task(1, "A", due=day, importance="high", urgency="high", sort_order=0),
        task(2, "B", due=day, importance="high", urgency="high", sort_order=1),
    ]
    check(
        "旧数据同档错开 30 分钟",
        [item.clock for item in entries_on(legacy, day)],
        ["09:00", "09:30"],
    )

    mixed = [
        task(1, "精确 09:00", due=day, at=time(9, 0), importance="high", urgency="high", sort_order=0),
        task(2, "大致 09:00", due=day, importance="high", urgency="high", sort_order=1),
        task(3, "精确 09:30", due=day, at=time(9, 30), sort_order=2),
    ]
    placed = {item.task.title: item.clock for item in entries_on(mixed, day)}
    check("精确 09:00 不被挪动", placed["精确 09:00"], "09:00")
    check("精确 09:30 不被挪动", placed["精确 09:30"], "09:30")
    check("大致时刻绕开精确时刻", placed["大致 09:00"], "09:15")

    check("有截止时间（含定时）算已排期", unscheduled_count([timed, allday]), 0)
    check("没有截止日才算未排期", unscheduled_count([timed, task(9, "不限期")]), 1)


def test_storage_roundtrip() -> None:
    """旧库补列 + 写入契约：旧行 due_time 为 NULL，新行只存分钟精度。"""
    tmp = Path(tempfile.mkdtemp(prefix="cs-todo-due-"))
    engine = None
    try:
        legacy_db = tmp / "legacy.db"
        conn = sqlite3.connect(legacy_db)
        conn.execute(
            "CREATE TABLE tasks ("
            "id INTEGER NOT NULL PRIMARY KEY, title VARCHAR(200) NOT NULL, "
            "importance VARCHAR NOT NULL, urgency VARCHAR NOT NULL, "
            "category VARCHAR NOT NULL, status VARCHAR NOT NULL, "
            "labels VARCHAR(1000) NOT NULL, note VARCHAR(2000) NOT NULL, "
            "sort_order INTEGER NOT NULL, due_date DATE, parent_id INTEGER, "
            "created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL, "
            "completed_at DATETIME)"
        )
        conn.execute(
            "INSERT INTO tasks (id, title, importance, urgency, category, status, "
            "labels, note, sort_order, due_date, parent_id, created_at, updated_at, completed_at) "
            "VALUES (1, '旧任务', 'high', 'low', 'work', 'pending', '', '', 0, "
            "'2026-12-20', NULL, '2026-12-01 00:00:00', '2026-12-01 00:00:00', NULL)"
        )
        conn.commit()
        conn.close()

        engine = create_engine(
            f"sqlite:///{legacy_db}", connect_args={"check_same_thread": False}
        )
        sqlite._engine = engine
        repo = SqliteTaskRepository()
        repo.initialize()
        old = repo.get(1)
        assert old is not None
        check("旧行补列后 due_time 为 NULL", old.due_time, None)
        check("旧行的截止日原样保留", old.due_date, date(2026, 12, 20))

        service = TaskServiceImpl(repo)
        created = service.create_task(
            TaskDraft(title="新任务", due_date=date(2026, 12, 20), due_time=time(9, 30, 45))
        )
        check("新建写入按分钟规整", created.due_time, time(9, 30))
        reloaded = service.get_task(created.id or 0)
        assert reloaded is not None
        check("时刻读回来仍是 time", reloaded.due_time, time(9, 30))

        cleared = service.update_task(created.id or 0, TaskChanges(due_date=None))
        assert cleared is not None
        check("清空日期连带清空时刻", (cleared.due_date, cleared.due_time), (None, None))

        restored = service.update_task(
            created.id or 0,
            TaskChanges(due_date=date(2027, 1, 2), due_time=time(7, 0)),
        )
        assert restored is not None
        check("重新设置日期+时刻", (restored.due_date, restored.due_time), (date(2027, 1, 2), time(7, 0)))
    finally:
        # 先释放连接再删临时目录：Windows 上开着句柄的文件删不掉。
        if engine is not None:
            engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    """跑完四组自检并返回退出码。"""
    test_default_and_floor()
    test_date_only_wording()
    test_timed_wording()
    test_overdue_rule()
    test_agenda_placement()
    test_storage_roundtrip()

    if _FAILED:
        print(f"截止时间自检失败：{len(_FAILED)} 项（通过 {_PASSED} 项）")
        for item in _FAILED:
            print(" -", item)
        return 1
    print(f"截止时间自检通过：{_PASSED} 项断言（默认时刻 / 分钟规整 / 逾期判定 /")
    print("文案规则表 / 日历落位 / 旧库迁移与写入契约）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())