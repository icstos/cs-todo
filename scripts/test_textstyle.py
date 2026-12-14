"""最小验证：``TextStyle`` 在样式槽位里是**整体替换**，而不是合并。

主题字体设为 Consolas（等宽，与平台默认字体宽度差很大）。两个按钮除字体族外完全相同：
A 显式写 ``font_family``、B 只写字号。

* 若是合并 → B 继承主题的 Consolas，两行同宽；
* 若是替换 → B 的族名被清空、退回平台默认，两行不同宽。

窗口量出宽度后把结论显示在界面上（不闪退、只看界面即可）。

运行：``py -3.12 scripts/test_textstyle.py``
"""

from __future__ import annotations

import flet as ft


def main(page: ft.Page) -> None:
    sample = "AaBbGgQqRr 0123456789 TextStyle"

    page.theme = ft.Theme(font_family="Consolas")
    page.add(
        ft.Text(sample, style=ft.TextStyle(size=14)),
        ft.Text(sample),
        ft.Button(sample, style=ft.ButtonStyle(text_style=ft.TextStyle(size=14))),
        ft.Button(sample),
    )


if __name__ == "__main__":
    ft.run(main)
