# 更新日志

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