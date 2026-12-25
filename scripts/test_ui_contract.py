"""cs-ui 1.2.0（flet 1.2.0）契约自检：版本基线 + 公共 API + 已弃用写法护栏。

不启动窗口、只读文件（不连数据库），几十毫秒跑完，退出码即结论：

* ``0`` —— 全部断言通过；
* ``1`` —— 有断言失败，逐条打印「期望 / 实际」。

覆盖四类容易被静默破坏的约定：

1. **版本基线** —— cs-ui / flet 都落在 1.2 系列，cs-ui 版本不低于 1.2.0；
2. **公共面存在** —— 源码里出现的 ``ui.*`` / ``ui.Icons.*`` / ``ui.Colors.*``
   在当前 cs-ui 上真的存在（cs-ui 清理旧 API 时立即报警）；
3. **flet 1.2 新语义** —— ``SegmentedButton.selected`` 是 set、悬停载荷过
   ``ui.core.events.truthy``、键盘事件 ``KeyboardKey`` 经 :func:`shortcut_of`
   归一成字符串、``Calendar.select`` 回调可用；``SelectBox`` 宽度不少于 80
   （cs-ui 1.2 自带箭头，70 会裁掉两位数）；
4. **已弃用写法不回流** —— 输入框的零散边框字段 / ``InputBorder.OUTLINE`` /
   ``dropdownm2`` / ``DataTable2`` 一律不得再出现在源码里。

运行：``python scripts/test_ui_contract.py``
"""
from __future__ import annotations

import ast
import datetime
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import ui  # noqa: E402
from ui.core.events import truthy  # noqa: E402

from cs_todo.view.due_picker import TIME_BOX_WIDTH  # noqa: E402
from cs_todo.view.hooks import shortcut_of  # noqa: E402

_SOURCE_ROOT = ROOT / "src" / "cs_todo"
_DEPRECATED_INPUT_KWARGS = frozenset(
    {"border_radius", "border_color", "border_width", "focused_border_color",
     "focused_border_width", "focused_border_radius"}
)
_DEPRECATED_NAMES = frozenset({"dropdownm2", "DropdownM2", "DataTable2", "dropdown"})
_INPUT_CLASSES = frozenset({"TextField", "Input"})

_FAILED: list[str] = []
_PASSED: int = 0


def check(label: str, got: object, want: object) -> None:
    """一条断言：通过就计数，失败就记下「期望 / 实际」继续跑完剩余的。"""
    global _PASSED
    if got == want:
        _PASSED += 1
    else:
        _FAILED.append(f"{label}: 期望 {want!r}，实际 {got!r}")


def _source_files() -> list[Path]:
    return [
        path
        for path in sorted(_SOURCE_ROOT.rglob("*.py"))
        if "__pycache__" not in path.parts
    ]


def _version_tuple(text: str) -> tuple[int, ...]:
    """``"1.2.0"`` → ``(1, 2, 0)``；带后缀的 dev 版按数字前缀解析。"""
    parts: list[int] = []
    for piece in text.split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def test_versions() -> None:
    """依赖基线与运行时一致：cs-ui 1.2 系列对应 flet 1.2 系列。"""
    check("cs-ui 版本不低于 1.2.0", _version_tuple(ui.__version__) >= (1, 2, 0), True)
    check("cs-ui 版本落在 1.2 系列", _version_tuple(ui.__version__)[:2], (1, 2))
    check("cs-ui 声明的最低 flet", ui.FLET_MIN, "1.2.0")
    check("cs-ui 声明的 flet 系列", ui.FLET_SERIES, "1.2")
    check("运行时 flet 系列", _version_tuple(ui.ft.__version__)[:2], (1, 2))


def test_public_api_and_deprecations() -> None:
    """源码用到的 cs-ui 名字必须存在，且不得回流已弃用的旧写法。"""
    missing: list[str] = []
    deprecated: list[str] = []
    for path in _source_files():
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                if node.value.id == "ui":
                    if not hasattr(ui, node.attr):
                        missing.append(f"{rel}:L{node.lineno} ui.{node.attr}")
                    if node.attr in _DEPRECATED_NAMES:
                        deprecated.append(f"{rel}:L{node.lineno} ui.{node.attr}")
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute):
                owner = node.value
                if (
                    isinstance(owner.value, ast.Name)
                    and owner.value.id == "ui"
                    and owner.attr in {"Icons", "Colors"}
                    and not hasattr(getattr(ui, owner.attr), node.attr)
                ):
                    missing.append(f"{rel}:L{node.lineno} ui.{owner.attr}.{node.attr}")
                if owner.attr == "InputBorder" and node.attr in {
                    "OUTLINE", "UNDERLINE", "NONE"
                }:
                    deprecated.append(
                        f"{rel}:L{node.lineno} ui.InputBorder.{node.attr}"
                    )
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                owner = node.func.value
                if (
                    isinstance(owner, ast.Name)
                    and owner.id == "ui"
                    and node.func.attr in _INPUT_CLASSES
                ):
                    for keyword in node.keywords:
                        if keyword.arg in _DEPRECATED_INPUT_KWARGS:
                            deprecated.append(
                                f"{rel}:L{node.lineno} "
                                f"ui.{node.func.attr}({keyword.arg}=...)"
                            )
    check("源码使用的 ui 公共名字齐全", missing, [])
    check("源码不含已弃用 UI 写法", deprecated, [])


def test_flet12_semantics() -> None:
    """本机 cs-ui / flet 的新语义与项目适配层一致。"""
    segmented = ui.SegmentedButton(options=["a", "b"], selected=["a"])
    check("SegmentedButton.selected 已归一为 set", isinstance(segmented.selected, set), True)
    check("SegmentedButton 选中值", segmented.selected, {"a"})

    check("truthy 认 bool True", truthy(True), True)
    check("truthy 认字符串 \"true\"", truthy("true"), True)
    check("truthy 认字符串 \"1\"", truthy("1"), True)
    check("truthy 不把 \"false\" 当悬停", truthy("false"), False)
    check("truthy 不把缺失载荷当悬停", truthy(None), False)

    escape = shortcut_of(
        types.SimpleNamespace(key=ui.ft.KeyboardKey.ESCAPE, ctrl=False)
    )
    check("键盘事件枚举键归一为字符串", (escape.key, escape.ctrl), ("Escape", False))
    new_task = shortcut_of(types.SimpleNamespace(key=ui.ft.KeyboardKey.N, ctrl=True))
    check("Ctrl+N 归一", (new_task.key, new_task.ctrl), ("N", True))

    picked: list[datetime.date] = []
    calendar = ui.Calendar(
        value=datetime.date(2026, 12, 25), on_select=picked.append
    )
    calendar.select(datetime.date(2026, 12, 26))
    check("Calendar.select 触发回调", picked, [datetime.date(2026, 12, 26)])
    check("Calendar.selected 跟随选中", calendar.selected, datetime.date(2026, 12, 26))

    check("时刻下拉宽度不被箭头裁切", TIME_BOX_WIDTH >= 80, True)


def main() -> int:
    """执行全部检查并返回进程退出码。"""
    test_versions()
    test_public_api_and_deprecations()
    test_flet12_semantics()
    if _FAILED:
        print(f"UI 契约自检失败：{len(_FAILED)} 项未通过（通过 {_PASSED} 项）")
        for item in _FAILED:
            print(" -", item)
        return 1
    print(
        f"UI 契约自检通过：{_PASSED} 项断言"
        "（版本基线 / 公共 API / 已弃用写法 / 分段 set / 悬停与键盘归一 / 日历与下拉）。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())