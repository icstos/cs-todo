"""后台任务自检：纯函数规则 + 持久化 + 异步调度 / 执行 / 生命周期。

不启动窗口、不碰真实数据库（临时目录里的 SQLite 与脚本），几秒钟跑完，退出码即结论：

* ``0`` —— 全部断言通过；
* ``1`` —— 有断言失败，逐条打印「期望 / 实际」。

覆盖范围对应实现里的几个唯一出口：

1. :mod:`cs_todo.models.background` —— 调度规则、脚本命令、默认提醒时刻；
2. :class:`SqliteBackgroundRepository` —— 建表、增删改查与运行记录级联；
3. :class:`BackgroundServiceImpl` —— 间隔通知、定时脚本（成功 / 失败）、
   周期刷新、暂停恢复、重启恢复、失败隔离与关闭清理；
4. :class:`TodoViewModelImpl` —— 事件驱动状态更新、提醒队列与生命周期方法。

运行：``python scripts/test_background.py``
"""
from __future__ import annotations

import asyncio
import logging
import sys
import tempfile
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from cs_todo.infra.scheduler_gateway import ApschedulerGateway  # noqa: E402
from cs_todo.infra.sqlite_background import SqliteBackgroundRepository  # noqa: E402
from cs_todo.models.background import (  # noqa: E402
    BackgroundEvent,
    BackgroundEventKind,
    BackgroundJobDraft,
    BackgroundRun,
    ScheduleSpec,
    build_script_command,
    default_run_at,
    next_occurrence,
    split_script_args,
)
from cs_todo.models.enums import (  # noqa: E402
    IntervalUnit,
    JobKind,
    RunStatus,
    ScheduleKind,
    Section,
)
from cs_todo.models.errors import InvalidScheduleError  # noqa: E402
from cs_todo.service.background_service import (  # noqa: E402
    BackgroundServiceImpl,
    clean_draft,
)
from cs_todo.viewmodel.todo_vm import TodoViewModelImpl  # noqa: E402

_FAILED: list[str] = []
_PASSED: int = 0


def check(label: str, got: object, want: object) -> None:
    """一条断言：通过就计数，失败就记下「期望 / 实际」继续跑完剩余的。"""
    global _PASSED
    if got == want:
        _PASSED += 1
    else:
        _FAILED.append(f"{label}: 期望 {want!r}，实际 {got!r}")


def check_raises(label: str, error_type: type[BaseException], action: object) -> None:
    """断言某段调用抛出指定异常类型。"""
    global _PASSED
    try:
        action()  # type: ignore[operator]
    except error_type:
        _PASSED += 1
    except Exception as error:  # noqa: BLE001
        _FAILED.append(f"{label}: 期望抛 {error_type.__name__}，实际 {type(error).__name__}")
    else:
        _FAILED.append(f"{label}: 期望抛 {error_type.__name__}，实际未抛出")


async def _wait_for(predicate: Callable[[], bool], timeout: float = 4.0) -> bool:
    """轮询等待条件成立（避免把测试绑死在固定 sleep 时长上）。"""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.05)
    return predicate()


class _FakeTaskService:
    """视图模型只需要的任务服务最小替身：不从真实数据库取任务。"""

    def __init__(self) -> None:
        self.tasks: list[object] = []

    def initialize(self) -> None:
        pass

    def list_tasks(self) -> list[object]:
        return list(self.tasks)

    def filter_tasks(self, tasks: list[object], **kwargs: object) -> list[object]:
        return list(tasks)

    def task_stats(self, tasks: list[object]) -> tuple[int, int]:
        return 0, len(tasks)


def _test_pure_rules() -> None:
    """调度规则、脚本命令与草稿校验。"""
    now = datetime(2026, 12, 18, 12, 0, 0)
    spec = ScheduleSpec(
        kind=ScheduleKind.INTERVAL,
        interval_value=5,
        interval_unit=IntervalUnit.MINUTES,
    )
    check("间隔总秒数", spec.interval_seconds, 300)
    check("下一次间隔触发", next_occurrence(spec, now), now + timedelta(minutes=5))
    daily = ScheduleSpec(kind=ScheduleKind.DAILY, daily_time=now.replace(hour=9, minute=30).time())
    check("每日已过时刻顺延到明天", next_occurrence(daily, now), datetime(2026, 12, 19, 9, 30))
    once = ScheduleSpec(kind=ScheduleKind.ONCE, run_at=now + timedelta(minutes=5))
    check("单次固定时刻", next_occurrence(once, now), now + timedelta(minutes=5))
    check("默认单次提醒 +5 分钟", default_run_at(now), now + timedelta(minutes=5))
    check("参数拆分（引号）", split_script_args('--name "hello world" --v 2'), ["--name", "hello world", "--v", "2"])
    py_cmd = build_script_command("demo.py", "--x 1")
    check("Python 脚本走解释器", py_cmd[:2], [sys.executable, "demo.py"])
    check("脚本参数跟随命令", py_cmd[2:], ["--x", "1"])

    # 草稿校验
    check_raises(
        "空名称",
        InvalidScheduleError,
        lambda: clean_draft(BackgroundJobDraft(name=" ", message="m")),
    )
    check_raises(
        "空通知内容",
        InvalidScheduleError,
        lambda: clean_draft(BackgroundJobDraft(name="n", message="  ")),
    )
    check_raises(
        "空脚本路径",
        InvalidScheduleError,
        lambda: clean_draft(BackgroundJobDraft(name="n", kind=JobKind.SCRIPT.value)),
    )
    check_raises(
        "间隔为 0",
        InvalidScheduleError,
        lambda: clean_draft(
            BackgroundJobDraft(name="n", message="m", interval_value=0)
        ),
    )
    check_raises(
        "单次时间已过",
        InvalidScheduleError,
        lambda: clean_draft(
            BackgroundJobDraft(
                name="n",
                message="m",
                schedule_kind=ScheduleKind.ONCE.value,
                run_at=now - timedelta(seconds=1),
            ),
            now=now,
        ),
    )
    check_raises(
        "周期刷新不支持每日",
        InvalidScheduleError,
        lambda: clean_draft(
            BackgroundJobDraft(
                name="n",
                kind=JobKind.REFRESH.value,
                schedule_kind=ScheduleKind.DAILY.value,
                daily_time=now.time(),
            )
        ),
    )
    cleaned = clean_draft(
        BackgroundJobDraft(
            name=" 喝水提醒 ",
            message="  起来喝口水  ",
            schedule_kind=ScheduleKind.INTERVAL.value,
            interval_value=15,
            interval_unit=IntervalUnit.SECONDS.value,
        ),
        now=now,
    )
    check("名称去空白", cleaned.name, "喝水提醒")
    check("内容去空白", cleaned.message, "起来喝口水")
    check("间隔单位保留", cleaned.interval_unit, "seconds")


def _test_repository(tmp: Path) -> None:
    """持久化：建表、增删改查、运行记录级联删除。"""
    repo = SqliteBackgroundRepository(tmp / "repo.db")
    repo.initialize()
    job = repo.create_job(
        BackgroundJobDraft(
            name="持久化任务",
            message="hello",
            schedule_kind=ScheduleKind.INTERVAL.value,
            interval_value=30,
            interval_unit=IntervalUnit.SECONDS.value,
        )
    )
    check("新建后获得 id", isinstance(job.id, int), True)
    check("列表包含新任务", [item.name for item in repo.list_jobs()], ["持久化任务"])
    updated = repo.update_job(job.id or 0, {"paused": True, "last_message": "最近一次"})
    check("局部更新 paused", updated.paused if updated else None, True)
    check("局部更新 last_message", updated.last_message if updated else None, "最近一次")
    stamp = datetime.now().astimezone()
    run = repo.create_run(
        BackgroundRun(
            job_id=job.id or 0,
            job_name=job.name,
            status=RunStatus.SUCCESS.value,
            message="完成",
            started_at=stamp,
            finished_at=stamp,
        )
    )
    check("运行记录写入", repo.list_runs(job.id or 0)[0].message, "完成")
    check("全局记录倒序可取", len(repo.list_runs()), 1)
    check("删除任务", repo.delete_job(job.id or 0), True)
    check("运行记录一并删除", repo.list_runs(), [])
    check("删除不存在的任务", repo.delete_job(999), False)
    # Windows 上连接池不释放会锁住临时目录里的 db 文件，退出时 rmtree 失败
    repo.dispose()


async def _test_scheduler_service(tmp: Path) -> None:
    """调度与执行：间隔通知、脚本成功 / 失败、刷新、暂停恢复、失败隔离。"""
    repo = SqliteBackgroundRepository(tmp / "scheduler.db")
    gateway = ApschedulerGateway()
    service = BackgroundServiceImpl(repo, gateway)
    events: list[BackgroundEvent] = []
    service.bind_listener(events.append)
    refreshed: list[int] = []
    service.set_refresh_action(lambda: (refreshed.append(1), "已刷新 3 条任务")[1])
    service.initialize()
    service.start(asyncio.get_running_loop())
    check("调度器已启动", service.ready, True)

    # 1) 间隔通知（1 秒）——循环触发 + 进度事件
    notify_job = service.add_job(
        BackgroundJobDraft(
            name="间隔提醒",
            kind=JobKind.NOTIFY.value,
            schedule_kind=ScheduleKind.INTERVAL.value,
            interval_value=1,
            interval_unit=IntervalUnit.SECONDS.value,
            message="该喝水啦",
        )
    )
    check("新建后有下次触发时刻", service.next_run(notify_job.id or 0) is not None, True)
    await _wait_for(lambda: len(service.list_runs(notify_job.id or 0)) >= 1)
    notify_runs = service.list_runs(notify_job.id or 0)
    check("间隔通知已触发", len(notify_runs) >= 1, True)
    check("通知记录成功", notify_runs[0].status, RunStatus.SUCCESS.value)
    check("通知摘要为消息内容", notify_runs[0].message, "该喝水啦")
    kinds = [event.kind for event in events]
    check("发出 started 事件", BackgroundEventKind.STARTED in kinds, True)
    check("发出 progress 事件", BackgroundEventKind.PROGRESS in kinds, True)
    check("发出 succeeded 事件", BackgroundEventKind.SUCCEEDED in kinds, True)

    # 2) 脚本成功
    good_script = tmp / "hello.py"
    good_script.write_text(
        "import sys, time\n"
        "print('hello', sys.argv[1] if len(sys.argv) > 1 else '', flush=True)\n"
        "time.sleep(1.2)\n",
        encoding="utf-8",
    )
    script_job = service.add_job(
        BackgroundJobDraft(
            name="健康检查脚本",
            kind=JobKind.SCRIPT.value,
            schedule_kind=ScheduleKind.DAILY.value,
            daily_time=datetime.now().time().replace(microsecond=0),
            script_path=str(good_script),
            script_args="world",
        )
    )
    check("立即运行返回 True", service.run_now(script_job.id or 0), True)
    await _wait_for(lambda: len(service.list_runs(script_job.id or 0)) >= 1, 5.0)
    script_runs = service.list_runs(script_job.id or 0)
    check("脚本执行成功", script_runs[0].status if script_runs else None, RunStatus.SUCCESS.value)
    check("脚本摘要含输出", "hello world" in (script_runs[0].message if script_runs else ""), True)
    check("脚本完整输出已记录", "hello world" in (script_runs[0].output if script_runs else ""), True)
    script_progress = [
        event.progress
        for event in events
        if event.kind is BackgroundEventKind.PROGRESS
        and event.job_id == script_job.id
        and event.progress is not None
    ]
    check("长脚本持续回报进度", len(set(script_progress)) >= 3, True)
    check("长脚本进度最终到 1.0", 1.0 in script_progress, True)

    # 3) 脚本失败：非零退出码记录失败，不影响其它任务
    bad_script = tmp / "fail.py"
    bad_script.write_text(
        "import sys\nprint('boom line')\nsys.exit(2)\n", encoding="utf-8"
    )
    bad_job = service.add_job(
        BackgroundJobDraft(
            name="会失败的脚本",
            kind=JobKind.SCRIPT.value,
            schedule_kind=ScheduleKind.INTERVAL.value,
            interval_value=1,
            interval_unit=IntervalUnit.HOURS.value,
            script_path=str(bad_script),
        )
    )
    service.run_now(bad_job.id or 0)
    await _wait_for(lambda: len(service.list_runs(bad_job.id or 0)) >= 1, 5.0)
    bad_runs = service.list_runs(bad_job.id or 0)
    check("失败状态已记录", bad_runs[0].status if bad_runs else None, RunStatus.FAILED.value)
    check("失败摘要含退出码", "2" in (bad_runs[0].message if bad_runs else ""), True)
    check("失败输出已留痕", "boom line" in (bad_runs[0].output if bad_runs else ""), True)
    check(
        "失败事件已发出",
        any(
            event.kind is BackgroundEventKind.FAILED
            and event.job_id == bad_job.id
            for event in events
        ),
        True,
    )
    # 失败后其它任务继续按计划运行
    before = len(service.list_runs(notify_job.id or 0))
    await _wait_for(
        lambda: len(service.list_runs(notify_job.id or 0)) > before
    )
    after = len(service.list_runs(notify_job.id or 0))
    check("失败不影响其它任务", after > before, True)

    # 4) 周期数据刷新（2 秒）
    refresh_job = service.add_job(
        BackgroundJobDraft(
            name="周期刷新",
            kind=JobKind.REFRESH.value,
            schedule_kind=ScheduleKind.INTERVAL.value,
            interval_value=2,
            interval_unit=IntervalUnit.SECONDS.value,
        )
    )
    await _wait_for(lambda: len(service.list_runs(refresh_job.id or 0)) >= 1, 5.0)
    refresh_runs = service.list_runs(refresh_job.id or 0)
    check("周期刷新已触发", len(refresh_runs) >= 1, True)
    check("刷新动作被调用", len(refreshed) >= 1, True)
    check("刷新摘要写入", refresh_runs[0].message if refresh_runs else None, "已刷新 3 条任务")

    # 5) 暂停 / 恢复 / 删除
    paused = service.pause_job(notify_job.id or 0)
    check("暂停持久化", paused.paused if paused else None, True)
    check("暂停后无下次触发", service.next_run(notify_job.id or 0), None)
    resumed = service.resume_job(notify_job.id or 0)
    check("恢复持久化", resumed.paused if resumed else None, False)
    check("恢复后重新排期", service.next_run(notify_job.id or 0) is not None, True)
    check("删除成功", service.delete_job(script_job.id or 0), True)
    check("删除后查不到", service.get_job(script_job.id or 0), None)
    check("删除后记录清空", service.list_runs(script_job.id or 0), [])
    check("重复删除返回 False", service.delete_job(script_job.id or 0), False)

    # 6) 关闭清理（幂等）
    service.shutdown()
    service.shutdown()
    await asyncio.sleep(0.2)
    check("关闭后调度器停止", gateway.running, False)


async def _test_restore(tmp: Path) -> None:
    """应用重启自动恢复任务；暂停保持暂停；过期单次标记错过。"""
    db_path = tmp / "restore.db"
    repo = SqliteBackgroundRepository(db_path)
    gateway = ApschedulerGateway()
    service = BackgroundServiceImpl(repo, gateway)
    service.initialize()
    service.start(asyncio.get_running_loop())
    interval_job = service.add_job(
        BackgroundJobDraft(
            name="恢复间隔任务",
            kind=JobKind.NOTIFY.value,
            schedule_kind=ScheduleKind.INTERVAL.value,
            interval_value=10,
            interval_unit=IntervalUnit.MINUTES.value,
            message="恢复我",
        )
    )
    paused_job = service.add_job(
        BackgroundJobDraft(
            name="恢复暂停任务",
            kind=JobKind.NOTIFY.value,
            schedule_kind=ScheduleKind.INTERVAL.value,
            interval_value=10,
            interval_unit=IntervalUnit.MINUTES.value,
            message="暂停我",
        )
    )
    service.pause_job(paused_job.id or 0)
    repo.create_job(
        BackgroundJobDraft(
            name="错过的单次任务",
            schedule_kind=ScheduleKind.ONCE.value,
            run_at=datetime.now() - timedelta(minutes=5),
            message="过期",
        )
    )
    service.shutdown()
    await asyncio.sleep(0.2)

    gateway2 = ApschedulerGateway()
    restored = BackgroundServiceImpl(repo, gateway2)
    restored.initialize()
    restored.start(asyncio.get_running_loop())
    by_name = {job.name: job for job in restored.list_jobs()}
    check("重启后任务仍在", set(by_name) >= {"恢复间隔任务", "恢复暂停任务"}, True)
    check("间隔任务重新排期", restored.next_run(by_name["恢复间隔任务"].id or 0) is not None, True)
    check("暂停任务保持暂停", by_name["恢复暂停任务"].paused, True)
    check("暂停任务未排期", restored.next_run(by_name["恢复暂停任务"].id or 0), None)
    missed = by_name["错过的单次任务"]
    check("过期单次任务标记完成", missed.finished, True)
    check("过期单次任务记失败", missed.last_status, RunStatus.FAILED.value)
    restored.resume_job(by_name["恢复暂停任务"].id or 0)
    check(
        "暂停任务恢复后可排期",
        restored.next_run(by_name["恢复暂停任务"].id or 0) is not None,
        True,
    )
    restored.shutdown()
    await asyncio.sleep(0.2)


async def _test_view_model(tmp: Path) -> None:
    """事件驱动：任务列表、进度、提醒队列与生命周期方法。"""
    repo = SqliteBackgroundRepository(tmp / "vm.db")
    gateway = ApschedulerGateway()
    service = BackgroundServiceImpl(repo, gateway)
    service.initialize()
    vm = TodoViewModelImpl(_FakeTaskService(), background=service)
    vm.bootstrap()
    service.start(asyncio.get_running_loop())
    vm.select_section(Section.BACKGROUND)
    check("视图模型分区切换", vm.view.background.scheduler_ready, True)
    vm.create_background_task(
        BackgroundJobDraft(
            name="视图模型提醒",
            kind=JobKind.NOTIFY.value,
            schedule_kind=ScheduleKind.INTERVAL.value,
            interval_value=1,
            interval_unit=IntervalUnit.SECONDS.value,
            message="到点啦",
        )
    )
    check("新建后列表可见", len(vm.view.background.jobs), 1)
    check("新建后关闭表单", vm.state.background_form_open, False)
    await _wait_for(
        lambda: vm.view.background.jobs[0].job.last_status == RunStatus.SUCCESS.value,
        5.0,
    )
    alerts = vm.claim_alerts()
    check("产生后台提醒", len(alerts) >= 1, True)
    check("提醒标题为任务名", alerts[0].title if alerts else None, "视图模型提醒")
    check("提醒正文为配置内容", alerts[0].body if alerts else None, "到点啦")
    check("再次领取不重放", vm.claim_alerts(), ())
    view_row = vm.view.background.jobs[0]
    check("运行后状态为成功", view_row.job.last_status, RunStatus.SUCCESS.value)
    check("运行后仍有下次触发", view_row.next_run_at is not None, True)
    vm.toggle_background_pause(view_row.job.id or 0)
    check("暂停计数更新", vm.view.background.paused, 1)
    vm.toggle_background_pause(view_row.job.id or 0)
    vm.open_background_history(view_row.job.id or 0)
    check("历史记录可查", len(vm.view.background.history_runs) >= 1, True)
    vm.close_background_history()
    vm.request_background_delete(view_row.job.id or 0)
    vm.confirm_background_delete()
    check("删除后列表为空", len(vm.view.background.jobs), 0)
    vm.shutdown_background()
    await asyncio.sleep(0.2)


async def _run_async() -> None:
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        _test_pure_rules()
        _test_repository(tmp)
        await _test_scheduler_service(tmp)
        await _test_restore(tmp)
        await _test_view_model(tmp)


def main() -> int:
    """执行全部自检并返回进程退出码。"""
    # 失败用例会刻意触发错误日志；自检只关心断言，不复述日志内容
    logging.getLogger("cs_todo.service.background_service").setLevel(logging.CRITICAL)
    asyncio.run(_run_async())
    if _FAILED:
        print(f"后台任务自检失败：{len(_FAILED)} 项未通过（通过 {_PASSED} 项）")
        for item in _FAILED:
            print(" -", item)
        return 1
    print(
        f"后台任务自检通过：{_PASSED} 项断言"
        "（规则校验 / 持久化 / 间隔通知 / 脚本成功与失败 / 周期刷新 /"
        " 暂停恢复 / 重启恢复 / 失败隔离 / 关闭清理 / 视图模型事件）。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())