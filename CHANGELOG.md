# 更新日志

## 3.0 网页版重构（2026-12-24）

去掉 PyQt5 桌面端，改为本地网页版：只监听 `127.0.0.1:11224` 的 HTTP 服务 + 系统默认浏览器界面；不再提供 exe / dmg / 启动器 / 安装卸载脚本，也不再有打包与发布工作流。

### 移除

- 删除 PyQt 桌面界面（`ui/main_window.py`、`ui/theme.py`、`ui/pages/`）、启动器 `_launcher.py` / `pdf2zh.vbs` / `pdf2zh.bat`、`pdf2zh.exe`、`VC_redist.x64.exe`、图标文件与安装/卸载/诊断脚本。
- 删除 `.github/` 工作流、`pdf2zh.spec`、`config/app.json`、`scripts/` 下全部打包/构建/校验脚本与 `diag_summary.py`，以及内嵌运行时 `core/`（含 PyQt5 库）。
- `requirements.in` / `requirements.txt` / `requirements-macos.txt` 去除 PyQt5、PyQt5-Qt5、pyqt5-sip。

### 新增与改造

- 启动方式改为前台脚本 `start.bat` / `start.sh`：检测系统 Python 3.10+（建议 3.12），在项目同目录自动创建 `.venv`，首次运行按 `requirements.txt`（macOS 用 `requirements-macos.txt`）安装依赖并写入 `.venv/.deps-ok`，每次启动调用 `scripts/sync_vendor.py` 同步 `vendor/pdf2zh`；默认用户已安装 Python，也可让 Agent 代装。
- 新增 `ui/server.py`：`127.0.0.1:11224` 本地 HTTP 服务与 JSON API（`/api/ping`、`/api/meta`、`/api/config`、`/api/job`、`/api/upload`、`/api/file/<id>/preview|thumb`、`/api/download/<token>`、`/api/open/<token>`、`/api/open-folder`、`/api/translate`、`/api/cancel`、`/api/test`、`/api/clear-cache`、`/api/quit` 等）；只允许单个 PDF（新上传替换旧文件并删除旧临时文件）；翻译任务在后台线程运行 `translate_one`；保留参数校验（加密/损坏 PDF、自定义页码、语言、AI 三项必填、公式字体正则、提示词模板、线程/分块范围钳制）。
- 重写 `ui/app.py`：前台运行、控制台与轮转日志 `logs/app.log`、未捕获异常记录、单实例（端口被本程序占用时把 PDF 转发给已有实例并打开浏览器标签）、自动打开默认浏览器。
- `ui/translate_worker.py` 去除 PyQt 依赖：删除 `TranslateWorker`，保留 `translate_one`，新增 `friendly_error(e, net_state)`；`ui/services.py` 改为纯标准库并新增同步 `test_connection()`。
- 浏览器界面 `ui/web/` 适配单文件/单语模型：只保留右侧预览区拖入单个 PDF；移除多文件列表、输出格式下拉、双语/并排按钮；保留服务内联配置、高级选项、主题切换、导入导出、预览工具条与「打开译文 / 输出文件夹 / 退出」。

### 测试与文档

- 删除 PyQt 离屏 UI 测试，新增 `tests/test_web_server.py` 覆盖本机 HTTP 接口（ping/meta/静态页、配置保存去除 `output_mode`、上传替换清理、预览渲染、参数校验、mock 翻译完成与下载、取消任务）；`tests/test_worker_mock.py` 去除 Qt 依赖并补充 `friendly_error` 与 `test_connection` 用例；共 30 项单测通过。
- 重写 `README.md`、`README_EN.md`、`INSTALL.md`；`THIRD_PARTY_NOTICES.md` 移除 PyQt5；`ui/version.py` 标题改为 `pdf2zh`（版本保持 3.0）。

## 3.0（2026-12-22）

保持版本号 3.0，界面与产品约束不变：PyQt5、极简双栏、仅 Bing / Google / AI（OpenAI 兼容、无预设）、仅单语输出、仅拖入单个 PDF、无快捷键、无 AI 问答 / 设置 / 历史记录 / 使用说明、无 Zotero。

### 修复与安全

- 新增 `app_paths.py` 统一只读资源根与可写目录：Windows 便携目录只读时回退 `%LOCALAPPDATA%\pdf2zh`，macOS 写入 `~/Library/Application Support/pdf2zh`，不再依赖 CWD 或写 `.app` 包体。
- 启动器日志改走统一日志目录，`startup_*.log` 仅保留最近 10 份，新增 2 MB × 3 轮转的 `app.log`；stdout/stderr 与未捕获异常写入日志；补齐 pikepdf 自带的 VC++ CRT 预载。
- 用户配置原子写入 + `.bak` 备份 + 损坏恢复 `.broken.json` + 进程内锁；Windows 使用 DPAPI（ctypes）加密敏感字段（`dpapi:` 前缀），兼容旧版 base64；Windows 收紧文件 ACL。
- pdf2zh 库不再把 `API_KEY`/`TOKEN` 等敏感字段写入第二份 `config.json`，并清理历史残留。
- 取消与错误分离：新增 `canceled` 信号与显式页面状态机（idle / busy / canceling），取消不弹错误框；忙时拖入新文件会先取消旧任务再切换。
- 翻译入口显式校验加密/损坏 PDF；自动术语与 OCR 分支接入失败拦截；`net_policy` 初始化失败直接报错，不再退化为无限重试。
- 页码自定义严格解析并校验文档页数，非法格式/越界不再静默回退全文；公式字体正则与提示词模板在开始前校验；导入提示词/术语库限制 1 MB、拒绝符号链接、检查 UTF-8 编码；导出覆盖前确认。
- 卸载脚本按本安装目录可执行路径结束进程（不再 `taskkill /im python.exe`），校验安装目录、先备份配置/输出、清理 DB 缓存、babeldoc 缓存与 OCR 模型目录。
- 安装脚本自动请求管理员权限，VC++ 运行库失败给出明确原因；桌面与开始菜单快捷方式带图标；写入安装清单；诊断脚本报告版本、脱敏配置摘要与缓存/日志/模型占用。

### 性能与正确性

- 预览改为独立渲染线程（线程私有 fitz 文档），页面缓存按字节预算 LRU 淘汰；缩略图后台生成，不再阻塞 GUI；切换主题只淘汰不匹配项。
- 翻译核心：分块翻译在同一次解析/渲染流程内按页暂停（不再每块重解析整篇）；线程池 converter 级复用；OpenAI 接收自定义 prompt 参与缓存键；空译文不入缓存；Google/Bing 超长文本分块；Bing sid 实例级缓存；缓存支持清空入口。
- 翻译输出原子落盘，文档/设备显式关闭；OCR 按源语言选择 RapidOCR 模型；在线请求显式超时；术语库模板值转义 `$`。
- 单实例命名按用户隔离；非 PDF 命令行参数在目标窗口提示「仅支持拖入单个 PDF 文件」。

### 工程化与发布

- 本地补丁 `vendor/pdf2zh` 纳入版本控制，构建脚本强制同步并做 import 冒烟；记录修改清单与上游基线。
- 新增 `tests/`（unittest，离线，含离屏 Qt）覆盖纯函数、配置、缓存键、网络策略、worker 与 UI 状态/预览。
- 增加 `LICENSE`（AGPL-3.0）、`THIRD_PARTY_NOTICES.md`、`scripts/diag_summary.py`、macOS `AppIcon.icns` 与签名/公证/DMG 校验和钩子；macOS 构建流程增加测试步骤。
- 文档更新为实际路径与安全模型。

### 已知限制

- `scikit-image` 未安装：当前链路不触发 `babeldoc.high_level` 的导入；若启用其排版主流程需补充依赖并验证。
- 非 Windows 平台敏感字段退化为 `b64:` 编码（非加密）；macOS 上未接 Keychain。
- macOS 签名、公证、Gatekeeper 行为与真机渲染仍需在 macOS 环境或 CI 中验证。
- 需求锁清单暂未附 wheel 哈希（离线环境无法生成/校验），已提供一致性与版本核查脚本。