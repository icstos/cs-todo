"""SQLite 实现：把数据库技术细节挡在 :class:`TaskRepository` 之后。

数据库位置与迁移前的 ``<项目根>/cs_todo.db`` 完全一致 —— 迁移不触碰用户数据。
``initialize()`` 同时负责历史库补列（``sort_order`` / ``labels`` / ``due_date`` /
``due_time`` / ``importance`` / ``urgency`` / ``parent_id`` / ``completed_at``）与排序回填。
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from sqlmodel import Session, SQLModel, create_engine, func, select

from cs_todo._paths import database_path
from cs_todo.infra.ports import TaskRepository
from cs_todo.models.enums import TaskStatus
from cs_todo.models.state import TaskChanges, TaskDraft
from cs_todo.models.task import Task

__all__ = ["DB_PATH", "SqliteTaskRepository"]

#: 允许被显式改成 ``None`` 的列：截止日（不限期）、截止时刻（全天）与父任务（独立任务）。
_NULLABLE = frozenset({"due_date", "due_time", "parent_id"})

#: 与迁移前相同：项目根目录下的 cs_todo.db；路径由 _paths 统一出口解析。
DB_PATH: Path = database_path()

_engine = create_engine(
    f"sqlite:///{DB_PATH}",
    echo=False,
    connect_args={"check_same_thread": False},
)


@contextmanager
def _session_scope() -> Iterator[Session]:
    """事务作用域：自动提交 / 回滚 / 关闭。"""
    session = Session(_engine, expire_on_commit=False)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


class SqliteTaskRepository(TaskRepository):
    """基于 SQLModel + SQLite 的仓储实现。"""

    def initialize(self) -> None:
        """建表并对历史库做幂等补列。"""
        SQLModel.metadata.create_all(_engine)
        self._migrate_legacy_columns()

    @staticmethod
    def _migrate_legacy_columns() -> None:
        """老库补列；只有补 ``sort_order`` 时才回填顺序，只有首次补 ``importance``
        时才把旧的 ``priority`` 换算成两个维度。

        回填只跟着 ``sort_order`` 走：那时所有行都是默认值 0，没有任何顺序可丢。
        补 ``labels`` / ``due_date`` / 两个维度时**不动**顺序 —— 用户拖出来的排列
        是数据的一部分，每次升级都重排成"最新创建在最前"，拖拽排序就白做了。
        """
        with _engine.connect() as conn:
            columns = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(tasks)")]

            needs_order_backfill = "sort_order" not in columns
            if needs_order_backfill:
                conn.exec_driver_sql(
                    "ALTER TABLE tasks ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0"
                )
            if "labels" not in columns:
                conn.exec_driver_sql(
                    "ALTER TABLE tasks ADD COLUMN labels TEXT NOT NULL DEFAULT ''"
                )
            if "due_date" not in columns:
                # 截止日可以没有：旧任务保持 NULL，界面就不画徽标
                conn.exec_driver_sql("ALTER TABLE tasks ADD COLUMN due_date DATE")
            if "due_time" not in columns:
                # 截止时刻可以没有：旧任务与“只定日期”的新任务都为 NULL（全天），
                # 界面照旧按日期与大致时段展示 —— 升级不改动任何已有数据的含义。
                conn.exec_driver_sql("ALTER TABLE tasks ADD COLUMN due_time TIME")
            if "parent_id" not in columns:
                # 老任务都是独立任务：整列为 NULL，层级从零开始建
                conn.exec_driver_sql("ALTER TABLE tasks ADD COLUMN parent_id INTEGER")
            if "completed_at" not in columns:
                # 完成时刻是新列：已完成的旧任务拿 ``updated_at`` 顶上（那是当时
                # 唯一可信的线索），之后新完成的都写真实时刻。只补一次，之后不再覆盖。
                conn.exec_driver_sql("ALTER TABLE tasks ADD COLUMN completed_at DATETIME")
                conn.exec_driver_sql(
                    "UPDATE tasks SET completed_at = updated_at "
                    "WHERE status = 'completed' AND completed_at IS NULL"
                )

            first_split = "importance" not in columns
            if first_split:
                # 默认落在第二象限（重要不紧急）：新写的任务多半还没到"立刻做"的火候
                conn.exec_driver_sql(
                    "ALTER TABLE tasks ADD COLUMN importance TEXT NOT NULL DEFAULT 'high'"
                )
            if "urgency" not in columns:
                conn.exec_driver_sql(
                    "ALTER TABLE tasks ADD COLUMN urgency TEXT NOT NULL DEFAULT 'low'"
                )
            if first_split and "priority" in columns:
                # 一维旧值 → 两个维度：高 = 重要且紧急、中 = 重要不紧急、低 = 都不。
                # 只搬一次：之后再跑，priority 已不再被读写。
                conn.exec_driver_sql(
                    "UPDATE tasks SET "
                    "importance = CASE priority WHEN 'low' THEN 'low' ELSE 'high' END, "
                    "urgency = CASE priority WHEN 'high' THEN 'high' ELSE 'low' END"
                )
            if "priority" in columns:
                # 唯一的旧列：数据已搬进两个维度，连索引一起丢掉，免得后来者误读。
                # SQLite < 3.35 不支持 DROP COLUMN —— 那就留着，不影响功能。
                conn.exec_driver_sql("DROP INDEX IF EXISTS ix_tasks_priority")
                try:
                    conn.exec_driver_sql("ALTER TABLE tasks DROP COLUMN priority")
                except Exception:  # noqa: BLE001 - 老 SQLite 不支持删列，留着即可
                    pass

            # create_all 只建缺失的**表**，不会给已有表补索引，这里补齐。
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_tasks_importance ON tasks (importance)"
            )
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_tasks_urgency ON tasks (urgency)"
            )
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_tasks_parent_id ON tasks (parent_id)"
            )
            conn.commit()

        if not needs_order_backfill:
            return

        with _session_scope() as session:
            rows = session.exec(select(Task).order_by(Task.created_at.desc())).all()
            for index, task in enumerate(rows):
                task.sort_order = index
                session.add(task)

    def list(self) -> list[Task]:
        """按 ``sort_order`` 升序返回全部任务。"""
        with _session_scope() as session:
            rows = session.exec(select(Task).order_by(Task.sort_order.asc())).all()
            # 载入内存后立即关闭 session，避免延迟加载问题。
            return list(rows)

    def get(self, task_id: int) -> Task | None:
        """按 id 取任务。"""
        with _session_scope() as session:
            return session.get(Task, task_id)

    def create(self, draft: TaskDraft) -> Task:
        """新建任务，排到当前最前。"""
        with _session_scope() as session:
            min_order: int | None = session.exec(select(func.min(Task.sort_order))).one()
            sort_order = (min_order - 1) if min_order is not None else 0
            task = Task(
                title=draft.title,
                importance=draft.importance,
                urgency=draft.urgency,
                category=draft.category,
                note=draft.note,
                labels=draft.labels,
                due_date=draft.due_date,
                due_time=draft.due_time,
                parent_id=draft.parent_id,
                sort_order=sort_order,
            )
            session.add(task)
            session.commit()
            session.refresh(task)
            return task

    def update(self, task_id: int, changes: TaskChanges) -> Task | None:
        """局部更新任务字段。"""
        with _session_scope() as session:
            task = session.get(Task, task_id)
            if task is None:
                return None
            for key, value in changes.items():
                if not hasattr(task, key):
                    continue
                # 允许改成 None 的只有三个“清空有意义”的字段：截止日（不限期）、
                # 截止时刻（回到全天）、父任务（提升为独立任务）。其余字段的 None
                # 一律当作“没改”。完成态不走这里 —— 它要连带 ``completed_at``。
                if value is None and key not in _NULLABLE:
                    continue
                setattr(task, key, value)
            task.updated_at = datetime.now(timezone.utc)
            session.add(task)
            session.commit()
            session.refresh(task)
            return task

    def set_status(self, task_id: int, status: str) -> Task | None:
        """写入完成态，并同步维护 ``completed_at``。

        完成时刻只在**真正完成的那一刻**发生一次：已经是完成态再写一次完成，
        不会把时间刷新成"刚刚"（日历里的绿色条目就不该无故往前跳）。
        """
        with _session_scope() as session:
            task = session.get(Task, task_id)
            if task is None:
                return None
            now = datetime.now(timezone.utc)
            if status == TaskStatus.COMPLETED.value:
                if task.completed_at is None:
                    task.completed_at = now
            else:
                task.completed_at = None
            task.status = status
            task.updated_at = now
            session.add(task)
            # 不能在这里 refresh()：它会用库里的旧值覆盖刚改的 status，
            # 而提交发生在 session_scope 退出时 —— 结果就是勾选永远不落库。
            return task

    def delete(self, task_id: int) -> bool:
        """删除任务；它下面的子任务一并删除（同一个事务）。

        一次事务而不是"先删子再删父"两次往返：中途失败不会留下没有父任务的孤儿。
        """
        with _session_scope() as session:
            task = session.get(Task, task_id)
            if task is None:
                return False
            for child in session.exec(select(Task).where(Task.parent_id == task_id)).all():
                session.delete(child)
            session.delete(task)
            return True

    def reorder(self, ordered_ids: list[int]) -> None:
        """按 id 列表持久化排序。"""
        with _session_scope() as session:
            id_to_order = {task_id: index for index, task_id in enumerate(ordered_ids)}
            rows = session.exec(select(Task).where(Task.id.in_(ordered_ids))).all()
            for task in rows:
                task.sort_order = id_to_order[task.id]
                task.updated_at = datetime.now(timezone.utc)
                session.add(task)