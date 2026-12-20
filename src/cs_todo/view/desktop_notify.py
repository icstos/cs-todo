"""系统桌面通知桥：后台 / 最小化时把提醒交给 ``flet-notifications``。

只在窗口失焦或最小化时使用；前台提醒走 cs-ui 的 ``Notification`` 卡片。
所有调用都吞掉平台异常并返回 ``False``，由调用方降级成应用内通知 ——
权限被拒、平台不支持或桥接失败都不该影响任务本身继续执行。
"""
from __future__ import annotations

import logging
import time
from typing import Any

try:  # 缺少扩展时仍可运行，只是全部降级为应用内通知
    from flet_notifications import Notifications
except Exception:  # pragma: no cover - 依赖缺失时的容错分支
    Notifications = None  # type: ignore[assignment]

__all__ = ["DesktopNotifyBridge", "create_desktop_bridge"]

_log = logging.getLogger(__name__)

#: flet-notifications 要求的通知 id 是 32 位有符号整数。
_MAX_NOTIFICATION_ID: int = 2_000_000_000


class DesktopNotifyBridge:
    """对 ``flet_notifications.Notifications`` 的薄封装：权限只问一次、id 递增。"""

    def __init__(self, service: Any) -> None:
        self._service = service
        self._asked = False
        # 从时间戳起步，避免每次启动都从 1 开始而覆盖系统通知历史里的同 id 卡片
        self._next_id = (time.time_ns() // 1_000_000) % _MAX_NOTIFICATION_ID + 1

    async def push(self, title: str, body: str) -> bool:
        """发送一条系统通知。

        Args:
            title: 通知标题。
            body: 通知正文。

        Returns:
            ``True`` 表示已交给系统通知服务；``False`` 表示应降级为应用内提醒。
        """
        try:
            if not self._asked:
                self._asked = True
                allowed = await self._service.request_permissions()
                if allowed is False:
                    _log.info("系统通知权限未授予，降级为应用内通知")
                    return False
            notification_id = self._next_id
            self._next_id = (
                1 if notification_id >= _MAX_NOTIFICATION_ID else notification_id + 1
            )
            await self._service.show(
                id=notification_id,
                title=title,
                body=body,
                payload="cs-todo:background",
            )
            return True
        except Exception:  # noqa: BLE001 - 平台不支持 / 桥接失败都降级处理
            _log.exception("发送系统桌面通知失败")
            return False


def create_desktop_bridge() -> DesktopNotifyBridge | None:
    """创建系统通知桥；扩展不可用或初始化失败时返回 ``None``。

    必须在组件渲染期（有页面上下文）调用：``Notifications`` 构造时会自动向当前
    页面注册服务。
    """
    if Notifications is None:
        return None
    try:
        service = Notifications(windows_app_name="cs-todo")
    except Exception:  # noqa: BLE001
        _log.exception("初始化系统通知服务失败")
        return None
    return DesktopNotifyBridge(service)