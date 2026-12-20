"""后台任务业务服务：校验、持久化、调度、异步执行、失败兜底与生命周期。

设计要点：

* **所有业务任务都是异步协程**，交给绑定页面事件循环的 ``AsyncIOScheduler``；
* **脚本执行只用 ``asyncio.create_subprocess_exec``**，不调用同步
  ``subprocess.run``，长脚本不会卡住界面；
* **失败隔离**：单个任务抛异常只记录本任务的失败与错误日志、发一条失败事件，
  不会向上冒泡，也不会影响其它任务；
* **进度回调**：执行器接收 ``progress(fraction, text)``，每次回报都是一条
  ``PROGRESS`` 事件，视图模型据此实时刷新进度条；
* **关闭清理**：``shutdown`` 取消运行中的协程、终止仍在执行的子进程并关闭调度器。
"""
from __future__ import annotations

import asyncio
import inspect
import locale
import logging
import traceback
from collections.abc import Callable
from datetime import datetime, time, timezone
from pathlib import Path

from cs_todo._paths import project_root
from cs_todo.infra.ports import BackgroundRepository, SchedulerGateway
from cs_todo.models.background import (
    MISFIRE_GRACE_SECONDS,
    BackgroundEvent,
    BackgroundEventKind,
    BackgroundJob,
    BackgroundJobChanges,
    BackgroundJobDraft,
    BackgroundRun,
    build_script_command,
    schedule_spec,
)
from cs_todo.models.enums import (
    IntervalUnit,
    JobKind,
    RunStatus,
    ScheduleKind,
)
from cs_todo.models.errors import InvalidScheduleError
from cs_todo.service.ports import BackgroundService, RefreshAction

__all__ = ["BackgroundServiceImpl", "ScriptExecutionError", "clean_draft"]

_log = logging.getLogger(__name__)


class ScriptExecutionError(RuntimeError):
    """脚本以非零退出码结束：附带输出摘要，供运行记录留痕。"""

    def __init__(self, message: str, output: str) -> None:
        super().__init__(message)
        self.output = output


def _utc_now() -> datetime:
    """带 UTC 时区的当前时间。"""
    return datetime.now(timezone.utc)


def clean_draft(draft: BackgroundJobDraft, *, now: datetime | None = None) -> BackgroundJobDraft:
    """校验并规整表单提交的任务草稿；不满足约束抛 :class:`InvalidScheduleError`。

    Args:
        draft: 表单提交的原始字段。
        now: 本地 naive 当前时间，便于测试注入。

    Returns:
        去掉首尾空白、按类型清空无关字段后的新草稿。

    Raises:
        InvalidScheduleError: 名称 / 内容 / 路径 / 调度规则不合法。
    """
    current = now if now is not None else datetime.now()
    name = draft.name.strip()
    if not name:
        raise InvalidScheduleError("任务名称不能为空")
    try:
        kind = JobKind(draft.kind)
    except ValueError as error:
        raise InvalidScheduleError("未知的任务类型") from error
    try:
        schedule_kind = ScheduleKind(draft.schedule_kind)
    except ValueError as error:
        raise InvalidScheduleError("未知的调度方式") from error
    try:
        unit = IntervalUnit(draft.interval_unit)
    except ValueError as error:
        raise InvalidScheduleError("间隔单位只支持秒 / 分钟 / 小时") from error

    try:
        interval_value = int(draft.interval_value)
    except (TypeError, ValueError):
        interval_value = 0

    daily_time: time | None = None
    run_at: datetime | None = None
    if kind is JobKind.REFRESH and schedule_kind is not ScheduleKind.INTERVAL:
        raise InvalidScheduleError("周期刷新仅支持间隔循环")
    if schedule_kind is ScheduleKind.INTERVAL:
        if interval_value < 1:
            raise InvalidScheduleError("间隔需为正整数")
    elif schedule_kind is ScheduleKind.DAILY:
        if interval_value < 1:
            interval_value = 10
        if draft.daily_time is None:
            raise InvalidScheduleError("请选择每天的触发时刻")
        daily_time = time(draft.daily_time.hour, draft.daily_time.minute)
    else:
        if interval_value < 1:
            interval_value = 10
        if draft.run_at is None:
            raise InvalidScheduleError("请选择单次触发时间")
        run_at = draft.run_at.replace(second=0, microsecond=0)
        if run_at <= current:
            raise InvalidScheduleError("触发时间需晚于当前时间")

    message = ""
    script_path = ""
    script_args = ""
    if kind is JobKind.NOTIFY:
        message = draft.message.strip()
        if not message:
            raise InvalidScheduleError("通知内容不能为空")
    elif kind is JobKind.SCRIPT:
        script_path = draft.script_path.strip()
        script_args = draft.script_args.strip()
        if not script_path:
            raise InvalidScheduleError("脚本路径不能为空")
    # REFRESH 不需要额外字段：把无关文本清空，避免脏数据残留

    return BackgroundJobDraft(
        name=name,
        kind=kind.value,
        schedule_kind=schedule_kind.value,
        interval_value=interval_value,
        interval_unit=unit.value,
        daily_time=daily_time,
        run_at=run_at,
        message=message,
        script_path=script_path,
        script_args=script_args,
    )


class BackgroundServiceImpl(BackgroundService):
    """默认后台任务服务。持久化与调度都通过端口注入，业务层不认识 SQLite / APScheduler。"""

    def __init__(
        self,
        repository: BackgroundRepository,
        scheduler: SchedulerGateway,
    ) -> None:
        self._repo = repository
        self._scheduler = scheduler
        self._listener: Callable[[BackgroundEvent], None] | None = None
        self._refresh_action: RefreshAction | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._started = False
        self._shutting_down = False
        self._running: set[int] = set()
        self._active_tasks: dict[int, asyncio.Task[None] | None] = {}
        self._processes: dict[int, asyncio.subprocess.Process] = {}
        self._manual_tasks: set[asyncio.Task[None]] = set()

    # ------------------------------------------------------------------ 装配
    @property
    def ready(self) -> bool:
        """调度器是否已启动并可以注册任务。"""
        return self._started and not self._shutting_down and self._scheduler.running

    def initialize(self) -> None:
        """初始化持久化表结构（幂等）。"""
        self._repo.initialize()

    def bind_listener(self, listener: Callable[[BackgroundEvent], None] | None) -> None:
        """绑定唯一事件监听者。"""
        self._listener = listener

    def set_refresh_action(self, action: RefreshAction | None) -> None:
        """注册周期数据刷新动作。"""
        self._refresh_action = action

    # ------------------------------------------------------------------ 事件
    def _emit(self, event: BackgroundEvent) -> None:
        """向监听者推送事件；监听者出错只记日志，不影响调度线程。"""
        listener = self._listener
        if listener is None:
            return
        try:
            listener(event)
        except Exception:  # noqa: BLE001 - 视图模型出错不应打断任务执行
            _log.exception("后台任务事件监听者抛出异常：%s", event)

    def _progress(self, job_id: int, fraction: float | None, text: str) -> None:
        """推送一条进度事件。"""
        self._emit(
            BackgroundEvent(
                BackgroundEventKind.PROGRESS,
                job_id=job_id,
                progress=fraction,
                message=text,
            )
        )

    # ------------------------------------------------------------------ 生命周期
    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        """绑定事件循环、启动调度器并恢复持久化任务。"""
        if self._started:
            return
        self._repo.initialize()
        self._loop = loop
        self._shutting_down = False
        try:
            self._scheduler.start(loop)
        except Exception:  # noqa: BLE001 - 调度器起不来也不能挡住界面启动
            _log.exception("后台调度器启动失败")
            self._emit(BackgroundEvent(BackgroundEventKind.CHANGED))
            return
        self._started = True
        changed = False
        now = datetime.now()
        for job in self._repo.list_jobs():
            if job.id is None or job.finished:
                continue
            try:
                if job.paused:
                    # 暂停任务也注册再暂停：恢复时直接 resume，无需重建触发器
                    self._register(job)
                    self._scheduler.pause_job(job.id)
                    continue
                if (
                    job.schedule_kind == ScheduleKind.ONCE.value
                    and job.run_at is not None
                    and job.run_at <= now
                    and (now - job.run_at).total_seconds() > MISFIRE_GRACE_SECONDS
                ):
                    self._repo.update_job(
                        job.id,
                        BackgroundJobChanges(
                            finished=True,
                            last_status=RunStatus.FAILED.value,
                            last_message="已错过计划时间",
                        ),
                    )
                    changed = True
                    continue
                self._register(job)
            except Exception:  # noqa: BLE001 - 单个任务恢复失败不影响其它任务
                _log.exception("恢复后台任务失败：id=%s", job.id)
        if changed:
            _log.info("重启时发现过期的单次后台任务，已标记为失败")
        self._emit(BackgroundEvent(BackgroundEventKind.CHANGED))

    def shutdown(self) -> None:
        """停止调度器、取消运行中的协程并终止子进程（幂等）。"""
        if self._shutting_down and not self._started:
            return
        self._shutting_down = True
        for task in list(self._active_tasks.values()):
            if task is not None and not task.done():
                task.cancel()
        for task in list(self._manual_tasks):
            if not task.done():
                task.cancel()
        for job_id in list(self._processes):
            self._terminate_process(job_id)
        try:
            self._scheduler.shutdown()
        except Exception:  # noqa: BLE001
            _log.debug("关闭调度器时出现异常（已忽略）", exc_info=True)
        try:
            self._repo.dispose()
        except Exception:  # noqa: BLE001
            _log.debug("释放数据库连接失败（已忽略）", exc_info=True)
        self._started = False
        self._manual_tasks.clear()

    # ------------------------------------------------------------------ 查询
    def list_jobs(self) -> list[BackgroundJob]:
        """返回全部后台任务。"""
        return self._repo.list_jobs()

    def get_job(self, job_id: int) -> BackgroundJob | None:
        """按 id 取后台任务。"""
        return self._repo.get_job(job_id)

    def list_runs(
        self, job_id: int | None = None, limit: int = 20
    ) -> list[BackgroundRun]:
        """按时间倒序返回运行记录。"""
        return self._repo.list_runs(job_id, limit)

    def next_run(self, job_id: int) -> datetime | None:
        """下一次触发时刻（本地 naive）。"""
        return self._scheduler.next_run_time(job_id)

    # ------------------------------------------------------------------ 增删改
    def _register(self, job: BackgroundJob) -> None:
        """把任务注册到调度器；回调闭包只捕获任务 id。"""
        job_id = job.id
        if job_id is None:
            raise InvalidScheduleError("后台任务缺少 id")

        async def callback() -> None:
            await self._execute_job(job_id)

        self._scheduler.add_job(job_id, schedule_spec(job), callback)

    def add_job(self, draft: BackgroundJobDraft) -> BackgroundJob:
        """校验、落库并注册任务。"""
        if self._shutting_down:
            raise InvalidScheduleError("程序正在关闭，暂时无法创建任务")
        cleaned = clean_draft(draft)
        job = self._repo.create_job(cleaned)
        try:
            if self._scheduler.running:
                self._register(job)
        except Exception as error:  # noqa: BLE001 - 注册失败回滚已落库记录
            _log.exception("注册后台任务失败：id=%s", job.id)
            if job.id is not None:
                self._repo.delete_job(job.id)
            raise InvalidScheduleError("无法注册调度任务，请稍后重试") from error
        self._emit(BackgroundEvent(BackgroundEventKind.CHANGED))
        return job

    def delete_job(self, job_id: int) -> bool:
        """删除任务：取消运行、移除调度并清理运行记录。"""
        job = self._repo.get_job(job_id)
        if job is None:
            return False
        self._cancel_active(job_id)
        self._scheduler.remove_job(job_id)
        deleted = self._repo.delete_job(job_id)
        if deleted:
            self._emit(BackgroundEvent(BackgroundEventKind.CHANGED))
        return deleted

    def pause_job(self, job_id: int) -> BackgroundJob | None:
        """暂停任务（持久化暂停态）。"""
        job = self._repo.get_job(job_id)
        if job is None or job.finished:
            return job
        if not job.paused:
            updated = self._repo.update_job(
                job_id, BackgroundJobChanges(paused=True)
            )
            self._scheduler.pause_job(job_id)
            self._emit(BackgroundEvent(BackgroundEventKind.CHANGED))
            return updated
        return job

    def resume_job(self, job_id: int) -> BackgroundJob | None:
        """恢复任务；已完成的单次任务不可恢复。"""
        job = self._repo.get_job(job_id)
        if job is None:
            return None
        if job.finished:
            raise InvalidScheduleError("单次任务已完成，无法恢复")
        if job.paused:
            updated = self._repo.update_job(
                job_id, BackgroundJobChanges(paused=False)
            )
            self._scheduler.resume_job(job_id)
            self._emit(BackgroundEvent(BackgroundEventKind.CHANGED))
            return updated
        return job

    def run_now(self, job_id: int) -> bool:
        """立刻手动执行一次（不改变原有调度）。"""
        if not self._started:
            raise InvalidScheduleError("调度器尚未启动")
        job = self._repo.get_job(job_id)
        if job is None:
            return False
        if job.finished:
            raise InvalidScheduleError("单次任务已完成，无法再次运行")
        if job_id in self._running:
            return False
        loop = self._loop
        if loop is None or loop.is_closed():
            return False
        loop.call_soon_threadsafe(self._spawn_manual, job_id)
        return True

    def _spawn_manual(self, job_id: int) -> None:
        """在事件循环线程里创建手动执行任务。"""
        if self._shutting_down or job_id in self._running:
            return
        task = asyncio.ensure_future(self._execute_job(job_id))
        self._manual_tasks.add(task)

        def done(finished: asyncio.Task[None]) -> None:
            self._manual_tasks.discard(finished)
            if not finished.cancelled():
                finished.exception()  # 取走异常，避免 "Task exception was never retrieved"

        task.add_done_callback(done)

    def _cancel_active(self, job_id: int) -> None:
        """取消某任务正在执行的协程并终止其子进程。"""
        task = self._active_tasks.get(job_id)
        if task is not None and not task.done():
            task.cancel()
        self._terminate_process(job_id)

    def _terminate_process(self, job_id: int) -> None:
        """终止任务的子进程（若仍在运行）。"""
        proc = self._processes.get(job_id)
        if proc is None or proc.returncode is not None:
            return
        try:
            proc.terminate()
        except ProcessLookupError:
            return
        except Exception:  # noqa: BLE001
            _log.debug("终止子进程失败：job=%s", job_id, exc_info=True)

    # ------------------------------------------------------------------ 执行
    async def _execute_job(self, job_id: int) -> None:
        """执行一次任务并记录结果；任何异常都在这里收口，不向外冒泡。"""
        if self._shutting_down:
            return
        job = self._repo.get_job(job_id)
        if job is None or job_id in self._running:
            return
        self._running.add(job_id)
        self._active_tasks[job_id] = asyncio.current_task()
        started_at = _utc_now()
        self._emit(
            BackgroundEvent(
                BackgroundEventKind.STARTED, job_id=job_id, message="开始执行"
            )
        )
        status = RunStatus.SUCCESS.value
        summary = ""
        output = ""
        try:
            kind = JobKind(job.kind)
            if kind is JobKind.NOTIFY:
                summary = job.message.strip() or "时间到啦"
                self._progress(job_id, 0.4, "正在发送提醒")
                await asyncio.sleep(0)
                self._progress(job_id, 1.0, "提醒已送达")
            elif kind is JobKind.SCRIPT:
                summary, output = await self._run_script(job, job_id)
            elif kind is JobKind.REFRESH:
                summary, output = await self._run_refresh(job_id, job.name)
            else:  # pragma: no cover - 枚举已穷尽
                raise ValueError(f"未知的任务类型：{job.kind}")
        except asyncio.CancelledError:
            self._terminate_process(job_id)
            raise
        except Exception as error:  # noqa: BLE001 - 失败兜底：记录并通知，不崩溃
            status = RunStatus.FAILED.value
            summary = str(error).strip() or type(error).__name__
            recorded_output = getattr(error, "output", None)
            output = (
                str(recorded_output)
                if recorded_output
                else traceback.format_exc(limit=6)[-1500:]
            )
            _log.exception("后台任务执行失败：id=%s name=%s", job_id, job.name)
        finally:
            self._running.discard(job_id)
            self._active_tasks.pop(job_id, None)
            self._processes.pop(job_id, None)

        finished_at = _utc_now()
        # 任务可能在执行期间被删除：不存在就只结束，不再写入孤儿记录
        if self._repo.get_job(job_id) is None:
            return
        changes: BackgroundJobChanges = {
            "last_run_at": finished_at,
            "last_status": status,
            "last_message": summary[:1000],
        }
        if job.schedule_kind == ScheduleKind.ONCE.value:
            changes["finished"] = True
        try:
            self._repo.update_job(job_id, changes)
            self._repo.create_run(
                BackgroundRun(
                    job_id=job_id,
                    job_name=job.name,
                    status=status,
                    message=summary[:500],
                    output=output[:2000],
                    started_at=started_at,
                    finished_at=finished_at,
                )
            )
        except Exception:  # noqa: BLE001 - 落库失败也不能让调度器崩掉
            _log.exception("写入后台任务运行记录失败：id=%s", job_id)
        self._emit(
            BackgroundEvent(
                BackgroundEventKind.SUCCEEDED
                if status == RunStatus.SUCCESS.value
                else BackgroundEventKind.FAILED,
                job_id=job_id,
                message=summary,
            )
        )

    async def _run_refresh(self, job_id: int, job_name: str) -> tuple[str, str]:
        """周期数据刷新：调用视图模型注册的重载动作并分阶段回报进度。"""
        self._progress(job_id, 0.15, "正在读取本地数据")
        await asyncio.sleep(0)
        action = self._refresh_action
        if action is None:
            result = "数据已刷新"
        else:
            outcome = action()
            if inspect.isawaitable(outcome):
                outcome = await outcome
            result = str(outcome or "数据已刷新")
        self._progress(job_id, 0.85, "正在更新界面")
        await asyncio.sleep(0)
        self._progress(job_id, 1.0, "刷新完成")
        return result, f"{job_name}: {result}"

    @staticmethod
    def _resolved_script_path(script_path: str) -> Path:
        """把用户填写的路径解析成绝对路径；相对路径按项目根目录解析。"""
        raw = Path(script_path).expanduser()
        return raw if raw.is_absolute() else (project_root() / raw)

    async def _run_script(
        self, job: BackgroundJob, job_id: int
    ) -> tuple[str, str]:
        """用异步子进程执行脚本，边收输出边回报进度。"""
        path = self._resolved_script_path(job.script_path)
        if not path.is_file():
            raise FileNotFoundError(f"脚本不存在：{job.script_path}")
        command = build_script_command(str(path), job.script_args)
        self._progress(job_id, 0.1, f"正在启动：{path.name}")
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(project_root()),
        )
        self._processes[job_id] = process
        lines: list[str] = []
        line_count = 0
        progress_value = 0.15
        last_emit = 0.0
        loop = asyncio.get_running_loop()
        preferred = locale.getpreferredencoding(False) or "utf-8"

        def decode(raw_line: bytes) -> str:
            """按 UTF-8 → 系统编码 → 容错替换的顺序解码子进程输出。"""
            for encoding in ("utf-8", preferred):
                try:
                    return raw_line.decode(encoding).rstrip()
                except UnicodeDecodeError:
                    continue
            return raw_line.decode("utf-8", errors="replace").rstrip()

        def report(text: str, step: float | None = None) -> None:
            nonlocal progress_value, last_emit
            if step is not None:
                progress_value = max(progress_value, min(0.9, step))
            now = loop.time()
            if now - last_emit >= 0.2 or step is None:
                last_emit = now
                self._progress(job_id, progress_value, text[:200])

        async def read_stream(
            stream: asyncio.StreamReader | None, *, stderr: bool
        ) -> None:
            nonlocal line_count
            if stream is None:
                return
            while True:
                raw_line = await stream.readline()
                if not raw_line:
                    return
                text = decode(raw_line)
                if not text:
                    continue
                line_count += 1
                lines.append(f"[stderr] {text}" if stderr else text)
                report(f"脚本输出：{text[:80]}", 0.15 + min(0.6, line_count * 0.05))

        async def heartbeat() -> None:
            nonlocal progress_value
            while True:
                await asyncio.sleep(1.0)
                progress_value = min(0.85, progress_value + 0.02)
                report("脚本运行中…")

        stdout_task = asyncio.create_task(read_stream(process.stdout, stderr=False))
        stderr_task = asyncio.create_task(read_stream(process.stderr, stderr=True))
        heartbeat_task = asyncio.create_task(heartbeat())
        try:
            await process.wait()
        except asyncio.CancelledError:
            self._terminate_process(job_id)
            raise
        finally:
            heartbeat_task.cancel()
            await asyncio.gather(
                stdout_task, stderr_task, heartbeat_task, return_exceptions=True
            )
            self._processes.pop(job_id, None)

        output = "\n".join(lines).strip()[-2000:]
        last_line = next((line for line in reversed(lines) if line.strip()), "")
        if process.returncode == 0:
            self._progress(job_id, 1.0, "脚本执行完成")
            summary = last_line[:160] if last_line else "脚本执行完成（无输出）"
            return summary, output
        reason = (
            f"脚本退出码 {process.returncode}"
            + (f"：{last_line[:120]}" if last_line else "")
        )
        raise ScriptExecutionError(reason, output)