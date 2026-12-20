"""APScheduler 适配器：把异步调度器藏进 :class:`SchedulerGateway` 之后。

* 使用 ``apscheduler.schedulers.asyncio.AsyncIOScheduler``，启动时显式绑定
  cs-ui 页面的 ``page.loop`` —— 所有任务回调都在主线程事件循环里执行，
  界面状态更新不需要跨线程加锁，也不存在"后台线程碰控件"的风险；
* 默认 ``misfire_grace_time=30`` / ``coalesce=True`` / ``max_instances=1``：
  错过的触发最多补 30 秒、积压只合并成一次、同一任务永不并发堆积；
* 禁止同步调度器（``BlockingScheduler`` / ``BackgroundScheduler``）—— 它们会
  另起线程或阻塞主线程，既破坏 UI 线程模型又会拖住窗口。
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, time
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from tzlocal import get_localzone

from cs_todo.infra.ports import SchedulerGateway
from cs_todo.models.background import MISFIRE_GRACE_SECONDS, ScheduleSpec
from cs_todo.models.enums import ScheduleKind

__all__ = [
    "COALESCE",
    "MAX_INSTANCES",
    "MISFIRE_GRACE_SECONDS",
    "ApschedulerGateway",
    "job_key",
]

#: 调度默认值：与验收要求逐项对应，集中在这里只写一次。
COALESCE: bool = True
MAX_INSTANCES: int = 1

_log = logging.getLogger(__name__)


def job_key(job_id: int) -> str:
    """业务任务 id → APScheduler 任务 id（加前缀避免与其它 job store 撞名）。"""
    return f"background-{job_id}"


class ApschedulerGateway(SchedulerGateway):
    """AsyncIOScheduler 的薄适配：只负责注册触发器、暂停恢复与查询。"""

    def __init__(self) -> None:
        self._scheduler: AsyncIOScheduler | None = None
        self._timezone = get_localzone()

    @property
    def running(self) -> bool:
        """调度器是否正在运行。"""
        scheduler = self._scheduler
        return bool(scheduler is not None and scheduler.running)

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        """绑定给定事件循环并启动调度器；重复调用幂等。"""
        if self.running:
            return
        scheduler = AsyncIOScheduler(
            event_loop=loop,
            timezone=self._timezone,
            job_defaults={
                "misfire_grace_time": MISFIRE_GRACE_SECONDS,
                "coalesce": COALESCE,
                "max_instances": MAX_INSTANCES,
            },
        )
        scheduler.start()
        self._scheduler = scheduler

    def _require_scheduler(self) -> AsyncIOScheduler:
        scheduler = self._scheduler
        if scheduler is None or not scheduler.running:
            raise RuntimeError("调度器尚未启动")
        return scheduler

    def _trigger(self, spec: ScheduleSpec) -> Any:
        """把 :class:`ScheduleSpec` 翻译成 APScheduler 触发器（本地时区）。"""
        if spec.kind is ScheduleKind.INTERVAL:
            return IntervalTrigger(
                seconds=spec.interval_seconds,
                timezone=self._timezone,
            )
        if spec.kind is ScheduleKind.DAILY:
            moment: time = spec.daily_time or time(9, 0)
            return CronTrigger(
                hour=moment.hour,
                minute=moment.minute,
                second=0,
                timezone=self._timezone,
            )
        if spec.run_at is None:
            raise ValueError("单次任务缺少触发时刻")
        run_at = spec.run_at
        aware = (
            run_at.replace(tzinfo=self._timezone)
            if run_at.tzinfo is None
            else run_at.astimezone(self._timezone)
        )
        return DateTrigger(run_date=aware, timezone=self._timezone)

    def add_job(
        self,
        job_id: int,
        spec: ScheduleSpec,
        callback: Callable[[], Awaitable[None]],
    ) -> None:
        """按规则注册异步任务；同 id 覆盖旧任务。"""
        scheduler = self._require_scheduler()
        scheduler.add_job(
            callback,
            trigger=self._trigger(spec),
            id=job_key(job_id),
            name=f"background-{job_id}",
            replace_existing=True,
            misfire_grace_time=MISFIRE_GRACE_SECONDS,
            coalesce=COALESCE,
            max_instances=MAX_INSTANCES,
        )

    def remove_job(self, job_id: int) -> None:
        """移除任务；已被调度器自动回收（单次任务跑完）时静默忽略。"""
        scheduler = self._scheduler
        if scheduler is None or not scheduler.running:
            return
        try:
            scheduler.remove_job(job_key(job_id))
        except Exception:  # noqa: BLE001 - JobLookupError 等一律视为不存在
            return

    def pause_job(self, job_id: int) -> None:
        """暂停任务；不存在时静默忽略。"""
        scheduler = self._scheduler
        if scheduler is None or not scheduler.running:
            return
        try:
            scheduler.pause_job(job_key(job_id))
        except Exception:  # noqa: BLE001
            return

    def resume_job(self, job_id: int) -> None:
        """恢复任务；不存在时静默忽略。"""
        scheduler = self._scheduler
        if scheduler is None or not scheduler.running:
            return
        try:
            scheduler.resume_job(job_key(job_id))
        except Exception:  # noqa: BLE001
            return

    def next_run_time(self, job_id: int) -> datetime | None:
        """下一次触发时刻（本地 naive）；暂停 / 已移除 / 未启动均返回 ``None``。"""
        scheduler = self._scheduler
        if scheduler is None or not scheduler.running:
            return None
        try:
            job = scheduler.get_job(job_key(job_id))
        except Exception:  # noqa: BLE001
            return None
        if job is None or job.next_run_time is None:
            return None
        moment: datetime = job.next_run_time
        if moment.tzinfo is not None:
            return moment.astimezone().replace(tzinfo=None)
        return moment

    def shutdown(self) -> None:
        """停止调度器并释放定时器；重复调用幂等。"""
        scheduler = self._scheduler
        if scheduler is None:
            return
        self._scheduler = None
        try:
            scheduler.remove_all_jobs()
        except Exception:  # noqa: BLE001
            pass
        try:
            if scheduler.running:
                scheduler.shutdown(wait=False)
        except Exception:  # noqa: BLE001 - 事件循环将关闭时忽略
            _log.debug("调度器关闭时出现异常（已忽略）", exc_info=True)