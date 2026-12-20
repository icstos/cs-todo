"""后台任务 SQLite 实现：任务表、运行记录表与幂等建表。

与 :mod:`cs_todo.infra.sqlite` 共用同一个本地数据库文件（项目根下的
``cs_todo.db``），但使用独立引擎实例，便于测试时注入临时库路径。两张表通过
SQLModel 的 metadata 一起创建：``background_jobs`` 存自定义调度任务，
``background_runs`` 存每一次执行的结果摘要，应用重启后任务与历史都还在。
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from sqlmodel import Session, SQLModel, create_engine, delete, select

from cs_todo._paths import database_path
from cs_todo.infra.ports import BackgroundRepository
from cs_todo.models.background import (
    BackgroundJob,
    BackgroundJobChanges,
    BackgroundJobDraft,
    BackgroundRun,
)

__all__ = ["DB_PATH", "SqliteBackgroundRepository"]

#: 与主任务库一致：项目根目录下的 ``cs_todo.db``。
DB_PATH: Path = database_path()


def _utc_now() -> datetime:
    """带 UTC 时区的当前时间。"""
    return datetime.now(timezone.utc)


class SqliteBackgroundRepository(BackgroundRepository):
    """基于 SQLModel + SQLite 的后台任务仓储实现。"""

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path if db_path is not None else DB_PATH
        self._engine = create_engine(
            f"sqlite:///{self._db_path}",
            echo=False,
            connect_args={"check_same_thread": False},
        )

    @contextmanager
    def _session_scope(self) -> Iterator[Session]:
        """事务作用域：自动提交 / 回滚 / 关闭。"""
        session = Session(self._engine, expire_on_commit=False)
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def initialize(self) -> None:
        """建表（幂等）；首次运行同时创建任务表与运行记录表。"""
        SQLModel.metadata.create_all(self._engine)

    def list_jobs(self) -> list[BackgroundJob]:
        """返回全部后台任务（最近创建的在前）。"""
        with self._session_scope() as session:
            rows = session.exec(
                select(BackgroundJob).order_by(
                    BackgroundJob.created_at.desc(), BackgroundJob.id.desc()
                )
            ).all()
            return list(rows)

    def get_job(self, job_id: int) -> BackgroundJob | None:
        """按 id 取后台任务。"""
        with self._session_scope() as session:
            return session.get(BackgroundJob, job_id)

    def create_job(self, draft: BackgroundJobDraft) -> BackgroundJob:
        """新建后台任务并落库。"""
        with self._session_scope() as session:
            job = BackgroundJob(
                name=draft.name,
                kind=draft.kind,
                schedule_kind=draft.schedule_kind,
                interval_value=draft.interval_value,
                interval_unit=draft.interval_unit,
                daily_time=draft.daily_time,
                run_at=draft.run_at,
                message=draft.message,
                script_path=draft.script_path,
                script_args=draft.script_args,
            )
            session.add(job)
            session.commit()
            session.refresh(job)
            return job

    def update_job(
        self, job_id: int, changes: BackgroundJobChanges
    ) -> BackgroundJob | None:
        """局部更新后台任务；字段不存在时跳过，任务不存在返回 ``None``。"""
        with self._session_scope() as session:
            job = session.get(BackgroundJob, job_id)
            if job is None:
                return None
            for key, value in changes.items():
                if not hasattr(job, key):
                    continue
                setattr(job, key, value)
            job.updated_at = _utc_now()
            session.add(job)
            session.commit()
            session.refresh(job)
            return job

    def delete_job(self, job_id: int) -> bool:
        """删除任务及其全部运行记录（同一事务）。"""
        with self._session_scope() as session:
            job = session.get(BackgroundJob, job_id)
            if job is None:
                return False
            session.exec(delete(BackgroundRun).where(BackgroundRun.job_id == job_id))
            session.delete(job)
            return True

    def create_run(self, run: BackgroundRun) -> BackgroundRun:
        """追加一条运行记录。"""
        with self._session_scope() as session:
            session.add(run)
            session.commit()
            session.refresh(run)
            return run

    def list_runs(
        self, job_id: int | None = None, limit: int = 20
    ) -> list[BackgroundRun]:
        """按开始时间倒序返回运行记录。"""
        with self._session_scope() as session:
            statement = select(BackgroundRun)
            if job_id is not None:
                statement = statement.where(BackgroundRun.job_id == job_id)
            statement = statement.order_by(
                BackgroundRun.started_at.desc(), BackgroundRun.id.desc()
            ).limit(max(1, limit))
            return list(session.exec(statement).all())

    def dispose(self) -> None:
        """释放连接池持有的 SQLite 连接（Windows 上可立即解锁文件）。"""
        self._engine.dispose()