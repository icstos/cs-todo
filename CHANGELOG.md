# 变更记录

## 2026-12-25 适配 cs-ui 1.2.0（flet 1.2.0 正式版）

cs-ui 今日提交至 1.2.0：基线改为 flet 1.2.0 正式版，清理旧版兼容与冗余元素，
`SelectBox` 改由原生 `Dropdown` 自己画展开箭头，`SegmentedButton.selected` 固定为
`set[str]`，并公开 `ui.core.events.truthy`。本项目按实际用到的地方完成适配，同时补齐
面向开发者 / AI Agent 的护栏与导航：

| 位置 | 改动 |
| --- | --- |
| `view/due_picker.py` / `view/background_form.py` | 时刻下拉宽度 70 → 84（cs-ui 1.2 自带箭头，70 会把「12」裁成「1」）；两处共用 `TIME_BOX_WIDTH` 与 `picked_int`，消除重复实现 |
| `view/task_form.py` / `view/background_form.py` | 日期时间选择对话框宽度 360 → 420（放得下 84 宽的时刻下拉 + 定时/全天分段）；后台任务复用同一个 `CALENDAR_WIDTH` |
| `view/segments.py` | 按 flet 1.2 语义传 `selected={...}`；`_picked` 统一读 `e.data` 列表 / 控件选中集合，去掉跨版本猜测 |
| `view/hooks.py` | 新增 `shortcut_of(event)`：把 `ft.KeyboardKey` 枚举键归一为 `str`，`Shortcut.key` 契约始终是字符串 |
| `view/sidebar.py` / `task_item.py` / `quadrants.py` / `calendar.py` / `background.py` | 悬停载荷统一交给 `ui.core.events.truthy`，不再逐处手写字符串比较 |
| `view/design.py` / `search_bar.py` / 多处无用导入 | 去掉图标 `hasattr` 兼容分支与过期注释；清理未使用导入与局部变量 |
| `scripts/test_ui_contract.py`（新增，19 断言） | 护栏：cs-ui / flet 1.2 版本基线、源码用到的 `ui` 公共名字齐全、已弃用输入框边框 / `dropdownm2` / `DataTable2` 不回流、分段 set 语义、悬停与键盘归一、日历回调、下拉宽度下限 |
| `scripts/test_background.py` | `_test_repository` 结束释放 SQLite 连接（Windows 上不再锁住临时库导致自检退出码为 1） |
| `AGENTS.md`（新增） | 开发者 / AI Agent 项目导航：定位、架构红线、cs-ui 1.2 适配口径、场景 → 文件地图、标准验证与真机探针注意事项 |
| `README.md` / `README_CN.md` | 环境要求标为 cs-ui ≥ 1.2.0；项目结构、自检命令与断言数同步更新 |

验证：`check_architecture.py`（5 层 / 51 模块）、`compileall`、`test_ui_contract.py`（19）、
`test_due_time.py`（53）、`test_background.py`（76）全部通过；真机截图核对截止时间选择器、
后台任务表单、日历月视图与四象限在 1024×720 与 820×560 下均无裁切 / 溢出。

---

完善后台任务，集成基于 APScheduler 的统一后台任务与定时调度能力，覆盖「间隔循环通知、指定时间提醒、定时运行脚本、周期数据刷新」四大核心场景。
## 核心技术选型与规则
1. **调度器核心**：`apscheduler.schedulers.asyncio.AsyncIOScheduler`
    - 必须绑定 cs-ui 的 `page.loop` 事件循环，确保所有任务回调天然运行在主线程，UI 操作零线程安全问题
    - 禁止使用 `BlockingScheduler` / `BackgroundScheduler` 等同步调度器
    - 默认配置：`misfire_grace_time=30`、`coalesce=True`、`max_instances=1`，避免任务堆积与重复执行
2. **任务执行规范**：
    - 业务任务统一为异步协程函数，适配异步调度器
    - 外部脚本 / 命令执行：必须使用 `asyncio.subprocess` 异步子进程，禁止同步 `subprocess.run` 阻塞事件循环
3. **通知体系**：
    - 程序前台： cs-ui的Notification组件+ 状态文本更新
    - 程序后台 / 最小化：`flet-notifications` 系统桌面通知
4. **持久化规则**：自定义定时任务支持存入本地数据库，应用重启自动恢复

## 核心功能验收标准

1. **间隔通知场景**：可配置间隔时长（秒 / 分 / 时）、通知内容，循环触发弹窗 + 系统通知
2. **定时脚本场景**：可配置脚本路径、执行参数、定时规则，执行完成后通知结果（成功 / 失败、输出摘要）
3. **指定时间提醒**：支持选择具体日期时间，单次触发通知
4. **任务全生命周期管理**：新增、删除、暂停、恢复、查询全能力覆盖
5. **异常兜底**：任务执行失败不崩溃、不影响其他任务，自动记录错误并弹出失败通知
6. **生命周期绑定**：窗口关闭事件中自动调用调度器 `shutdown`，无进程残留、无资源泄漏
7. **长任务进度**：支持任务进度回调，实时更新 UI 进度条