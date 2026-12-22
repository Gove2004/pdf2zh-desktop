# 安装与使用说明

## 直接运行（推荐）

1. 把整个 `pdf2zh-desktop-win` 文件夹解压到任意位置（路径不要有中文和空格更稳妥）。
2. 双击 **`VC_redist.x64.exe`** 安装 Microsoft Visual C++ 运行库（版面检测模型需要；已装过可跳过）。
3. 双击 **`pdf2zh.vbs`**（或 `pdf2zh.exe` / `pdf2zh.bat`）启动。也可以双击 `install.bat`：非管理员时会自动请求提升权限，检查环境、补装 VC++ 运行库，创建带图标的桌面与开始菜单快捷方式，并写入 `install_manifest.txt`。

不需要安装 Python，运行环境已经在 `core\runtime` 里。

## 翻译一份 PDF

1. 把单个 PDF 拖到右侧预览区（一次只支持一个 PDF）。
2. 选翻译服务：
   - `Bing` / `Google`：免费，不用填密钥。
   - `AI`：OpenAI 兼容接口，在服务下拉框下方直接填写 API 地址、API 密钥、模型，填完自动保存。点右边「测试」用 `hello` 试翻一次确认配置可用。
3. 选源语言、目标语言、翻译页范围（自定义页码写 `1-5, 8`，格式错误或越界会在开始前提示，不会静默改成全文）。
4. 点「开始翻译」。翻译完成后右栏会自动预览译文，输出在可写的数据目录下：
   - Windows 安装目录可写：安装目录 `pdf2zh_files\文件名-mono.pdf`
   - Windows 安装在 `Program Files` 等只读位置：`%LOCALAPPDATA%\pdf2zh\pdf2zh_files\文件名-mono.pdf`
   - macOS：`~/Library/Application Support/pdf2zh/pdf2zh_files/文件名-mono.pdf`

「高级选项」（默认收起）里有：OCR 识别（纯图片扫描件）、扫描版 PDF 覆盖底图原文、翻译表格 / 图注、分块翻译、线程数、清空缓存、自定义提示词、术语库（仅 AI 服务可用）等。扫描件和超过 50 页的文件会自动勾选对应选项。界面只有一页「翻译」，左栏底部可以切换浅色 / 夜晚主题；没有任何快捷键。

## 配置、缓存与日志

- 用户配置：`%USERPROFILE%\pdf2zh_gui_config.json`（macOS 为 `~/pdf2zh_gui_config.json`）。写入是原子的，保留 `.bak`；损坏的配置会改名为 `*.broken.json` 并尝试从 `.bak` 恢复。Windows 下 API 密钥由当前用户 DPAPI 加密保存，并尽量收紧文件 ACL；非 Windows 平台退化为 `b64:` 编码（不是加密）。
- 翻译缓存：`~/.cache/pdf2zh/cache.v1.db`（可用 `PDF2ZH_CACHE_DIR` 覆盖）；高级选项里的「清空缓存」可删除并重建。
- OCR 模型：首次使用时下载到 `~/.pdf2zh_ocr_models/`。
- babeldoc 缓存：`~/.cache/babeldoc/`。
- 日志：安装目录 `logs/`（只读安装目录时为 `%LOCALAPPDATA%\pdf2zh\logs\`）。启动日志只保留最近 10 份，`app.log` 按 2 MB × 3 轮转。

## 常见问题

**双击没反应 / 闪退**：打开 `logs/` 目录看最新的 `startup_*.log` 和 `app.log`；或双击 `diagnostic.bat` 生成诊断报告（汇总运行时、依赖、应用版本、脱敏配置、输出/缓存/日志体积与最近日志）。

**提示版面检测模型加载失败**：运行 `VC_redist.x64.exe` 后重启；确认 `assets\doclayout_yolo.onnx` 存在。

**翻译到一半中断**：重新点「开始翻译」即可，已翻译的页面在 `~/.cache/pdf2zh/` 里，不会重复调用接口。

**不要了怎么卸载**：双击 `uninstall.bat`。它会校验安装目录、只结束本安装目录的进程，先把 `pdf2zh_files/`（以及只读回退目录中的输出）、用户配置与备份到 `%USERPROFILE%\pdf2zh_backup_日期`，再清理本程序文件及 `~/.cache/pdf2zh`、`~/.cache/babeldoc`、`~/.pdf2zh_ocr_models`、`~/.config/PDFMathTranslate`。

## 开发者：重建运行环境

需要 64 位 Python 3.12（带 pip）和一份源码包：

```powershell
pwsh -File scripts\build_env.ps1 -PythonExe "C:\Python312\python.exe"
```

- `requirements.in`：顶层依赖；`requirements.txt` / `requirements-macos.txt`：锁定版本（与 `core\site-packages` 实际内容一致，共享包版本由 `scripts\verify_release.py` 校验）。
- 本地补丁版 `pdf2zh` 不在 requirements 中，以仓库 `vendor/pdf2zh` 为准；脚本在安装依赖后同步它到 `core\site-packages\pdf2zh` 并做 import 冒烟。
- 脚本用 `core\runtime\python.exe` 生成 `config\app.json`；版本号只在 `ui\version.py` 改，改完跑一次 `core\runtime\python.exe scripts\gen_app_json.py`。
- `core\runtime` 缺失时加 `-RuntimeZip python-3.12.x-embed-amd64.zip`。
- 离线测试（无需新装依赖）：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
core\runtime\python.exe -m unittest discover -s tests -v
core\runtime\python.exe scripts\verify_release.py
```

- 重建启动器：`pwsh -File scripts\build_launcher_exe.ps1 -PythonExe "D:\python\python\python.exe"`。
- macOS 安装包：`bash scripts/build_macos.sh`（需要 macOS；可设置 `MACOS_SIGN_IDENTITY`、`NOTARY_PROFILE`）；产物为 `.dmg` 与 `.sha256`。