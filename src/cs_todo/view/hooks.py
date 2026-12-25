"""视图钩子：把视图模型的信号接到 cs-ui 的渲染周期。

这里是"纯 Python 视图模型"与"UI 框架"之间唯一的一层胶水：

* :func:`use_vm` —— 订阅视图模型的单次变更信号，写进 ``use_state`` 触发重渲染；
* :func:`use_notices` —— 播报一次性提示（由视图模型判定是否已播过）；
* :func:`use_shortcuts` —— 把键盘事件归一化后交给视图模型，卸载时解绑。

三个钩子都在组件顶层无条件调用，保证 hook 数量与顺序稳定。
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import ui

from cs_todo.models.background import BackgroundAlert
from cs_todo.models.enums import ToastTone
from cs_todo.models.events import Shortcut
from cs_todo.view.desktop_notify import create_desktop_bridge
from cs_todo.view.feedback import show_toast
from cs_todo.viewmodel.ports import TodoViewModel

__all__ = [
    "WindowFocusState",
    "chain_keyboard_handlers",
    "shortcut_of",
    "use_background_alerts",
    "use_notices",
    "use_shortcuts",
    "use_vm",
    "use_window_lifecycle",
]


def chain_keyboard_handlers(
    previous: Callable[[ui.KeyboardEvent], None] | None,
    handler: Callable[[ui.KeyboardEvent], None],
) -> Callable[[ui.KeyboardEvent], None]:
    """把新处理器接在旧处理器之前，返回组合后的单一回调。

    嵌入宿主时 ``page.on_keyboard_event`` 已经被外壳占用（全局搜索等）。
    直接覆盖会让双方互相抢线；这里串成一条链，先给新处理器，再给旧处理器。
    用 ``try/finally`` 保证新处理器失败时旧处理器仍收到事件。

    Args:
        previous: 页面上原有的处理器，独立运行时为 ``None``。
        handler: 本次要接入的处理器。

    Returns:
        可直接赋给 ``page.on_keyboard_event`` 的回调；``previous`` 为空时就是
        ``handler`` 本身，独立运行的行为完全不变。
    """
    if previous is None:
        return handler

    def chained(event: ui.KeyboardEvent) -> None:
        try:
            handler(event)
        finally:
            previous(event)

    return chained


def use_vm(vm: TodoViewModel, set_revision: Callable[[int], None]) -> None:
    """把视图模型的状态变更映射成组件重渲染。"""
    def setup() -> Callable[[], None]:
        def listener() -> None:
            set_revision(vm.revision)

        vm.bind(listener)
        listener()  # 兜住挂载前发生的状态变化

        def cleanup() -> None:
            vm.bind(None)

        return cleanup

    ui.use_effect(setup, [])


def use_notices(page: ui.Page, vm: TodoViewModel) -> None:
    """播报尚未播报的一次性提示。"""
    notice = vm.notice

    def setup() -> None:
        claimed = vm.claim_notice()
        if claimed is not None:
            show_toast(page, claimed.message, tone=claimed.tone.value)

    ui.use_effect(setup, [notice])


@dataclass(slots=True)
class WindowFocusState:
    """窗口前台状态：由 window 事件更新，后台提醒据此分流播报渠道。"""

    foreground: bool = True


def _is_foreground(page: ui.Page) -> bool:
    """读取窗口当前的焦点 / 最小化状态；非桌面环境按前台处理。"""
    window = getattr(page, "window", None)
    if window is None:
        return True
    minimized = bool(getattr(window, "minimized", False))
    focused = getattr(window, "focused", None)
    return not minimized and focused is not False


def use_window_lifecycle(page: ui.Page, vm: TodoViewModel) -> WindowFocusState:
    """绑定窗口焦点 / 关闭事件：跟踪前台状态，关闭时停止调度器。

    监听挂在 ``page.window.on_event`` 与 ``page.on_close`` 上，沿用键盘钩子的
    chaining 约定：若已有处理器，先更新自己再交给旧处理器，卸载时只恢复自己。
    """
    state = ui.use_ref(lambda: WindowFocusState(foreground=_is_foreground(page))).current

    def setup() -> Callable[[], None]:
        window = getattr(page, "window", None)
        previous_window = (
            getattr(window, "on_event", None) if window is not None else None
        )

        def window_handler(event: ui.WindowEvent) -> None:
            event_type = getattr(event, "type", None)
            kind = getattr(event_type, "value", event_type)
            if kind in ("focus", "show"):
                state.foreground = True
            elif kind in ("blur", "minimize", "hide", "close"):
                state.foreground = False
            elif kind in ("restore", "maximize", "unmaximize"):
                state.foreground = not bool(getattr(window, "minimized", False))
            if kind == "close":
                vm.shutdown_background()
            if previous_window is not None:
                previous_window(event)

        if window is not None:
            window.on_event = window_handler

        previous_close = getattr(page, "on_close", None)

        def close_handler(event: object) -> None:
            try:
                vm.shutdown_background()
            finally:
                if previous_close is not None:
                    previous_close(event)

        page.on_close = close_handler

        def cleanup() -> None:
            if window is not None and getattr(window, "on_event", None) is window_handler:
                window.on_event = previous_window
            if getattr(page, "on_close", None) is close_handler:
                page.on_close = previous_close

        return cleanup

    ui.use_effect(setup, [])
    return state


def _show_alert_card(page: ui.Page, alert: BackgroundAlert) -> None:
    """前台播报：cs-ui 的角落通知卡片（与 Message 回执分属两套语义）。"""
    styles: dict[str, ui.StyleType] = {
        ToastTone.SUCCESS.value: ui.StyleType.SUCCESS,
        ToastTone.INFO.value: ui.StyleType.INFO,
        ToastTone.WARNING.value: ui.StyleType.WARNING,
        ToastTone.ERROR.value: ui.StyleType.ERROR,
    }
    style = styles.get(alert.tone.value, ui.StyleType.INFO)
    duration = 6500 if alert.tone in (ToastTone.ERROR, ToastTone.WARNING) else 4500
    try:
        ui.Notification(
            alert.body,
            title=alert.title,
            style_type=style,
            duration=duration,
        ).show(page)
    except Exception:  # noqa: BLE001 - 通知展示失败不影响任务与界面
        pass


def use_background_alerts(
    page: ui.Page,
    vm: TodoViewModel,
    focus: WindowFocusState,
) -> None:
    """播报后台提醒：前台用 cs-ui Notification，后台 / 最小化用系统桌面通知。"""
    bridge = ui.use_ref(lambda: create_desktop_bridge()).current

    def setup() -> None:
        for alert in vm.claim_alerts():
            if focus.foreground or bridge is None:
                _show_alert_card(page, alert)
                continue

            async def deliver(current: BackgroundAlert = alert) -> None:
                delivered = await bridge.push(current.title, current.body)
                if not delivered:
                    _show_alert_card(page, current)

            page.run_task(deliver)

    ui.use_effect(setup, [vm.alert_seq])


def shortcut_of(event: ui.KeyboardEvent) -> Shortcut:
    """把原生键盘事件翻译成纯数据手势。

    flet 1.2 的 ``event.key`` 是 ``ft.KeyboardKey`` 枚举（与自己的字符串值相等）；
    这里统一转成字符串，使 :class:`Shortcut` 的契约始终是 ``str``，
    视图模型可以脱离 flet 类型比较 ``"N"`` / ``"F"`` / ``"Escape"``。
    """
    return Shortcut(key=str(event.key), ctrl=bool(event.ctrl))


def use_shortcuts(page: ui.Page, vm: TodoViewModel) -> None:
    """绑定页面级快捷键，视图只做事件翻译。

    页面若已有处理器（宿主外壳的全局搜索），会串成一条链而不是覆盖；
    带 Shift 的组合保留给宿主与系统，避免 Ctrl+Shift+F 同时打开全局搜索
    又把待办搜索框聚焦。
    """

    def setup() -> Callable[[], None]:
        previous = getattr(page, "on_keyboard_event", None)

        def handler(event: ui.KeyboardEvent) -> None:
            if getattr(event, "shift", False):
                return
            vm.on_shortcut(shortcut_of(event))

        chained = chain_keyboard_handlers(previous, handler)
        page.on_keyboard_event = chained

        def cleanup() -> None:
            # 只有仍由本钩子持有才恢复；后来者已接管时不反向覆盖。
            if getattr(page, "on_keyboard_event", None) is chained:
                page.on_keyboard_event = previous

        return cleanup

    ui.use_effect(setup, [])
