# 安装与使用说明

## 环境要求

- **Python 3.10 或更高版本**（建议 3.12）。Windows 从 python.org 安装时勾选 “Add python.exe to PATH”；macOS / Linux 确保 `python3` 在 PATH 中。
- 首次安装依赖需要联网（约数百 MB）。国内网络可先配置 pip 镜像源。
- 不需要安装 Microsoft Office、Qt 或额外运行库；Windows 上版面检测模型需要 Microsoft Visual C++ 2015-2022 运行库（x64，多数机器已自带；缺失时安装/修复即可）。

## 直接运行（推荐）

1. 把项目目录放到任意位置（不要放在只读目录里）。
2. Windows 双击 `start.bat`；macOS / Linux 在终端运行 `./start.sh`。
3. 首次启动会自动在项目同目录创建 `.venv`、安装 `requirements.txt`（macOS 为 `requirements-macos.txt`）里的依赖、同步 `vendor/pdf2zh`，然后启动本地服务并打开浏览器访问 `http://127.0.0.1:11224/`。
4. 服务在前台运行，终端窗口不要关闭；按 `Ctrl+C` 或界面左栏底部「退出」可关闭服务。

也可以直接让 Agent 帮忙安装：把项目目录发给 Agent，让它确认 Python 版本后运行 `start.bat` / `start.sh` 并处理报错。

### 手动安装（脚本失败或需要自定义环境时）

Windows（PowerShell / CMD）：

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe scripts\sync_vendor.py
.venv\Scripts\python.exe -m ui.app
```

macOS / Linux：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt   # macOS 用 requirements-macos.txt
.venv/bin/python scripts/sync_vendor.py
.venv/bin/python -m ui.app
```

Windows 下也可以把单个 PDF 路径作为参数传给 `start.bat` 或 `python -m ui.app`：`.\start.bat D:\paper\a.pdf`。

强制重装依赖：删除 `.venv` 目录后重新运行启动脚本。

## 翻译一份 PDF

1. 把单个 PDF 拖到右侧预览区（一次只支持一个 PDF；再次拖入会替换当前文件）。
2. 选翻译服务：
   - `Bing` / `Google`：免费，不用填密钥。
   - `AI`：OpenAI 兼容接口，在服务下拉框下方直接填写 API 地址、API 密钥、模型，填完自动保存。点右边「测试」用 `hello` 试翻一次确认配置可用。
3. 选源语言、目标语言、翻译页范围（自定义页码写 `1-5, 8`，格式错误或越界会在开始前提示，不会静默改成全文）。
4. 点「开始翻译」。完成后点「打开译文」用系统默认程序打开，或点「输出文件夹」定位。只输出单语版 `文件名-mono.pdf`，位置：
   - Windows / Linux：项目目录可写时为项目下 `pdf2zh_files\`；只读时为 `%LOCALAPPDATA%\pdf2zh\pdf2zh_files\`（Linux 为 `~/.local/share/pdf2zh/pdf2zh_files/`）
   - macOS：`~/Library/Application Support/pdf2zh/pdf2zh_files/`

「预览首页」只翻第一页快速看效果，不会改动已保存的页面范围设置。

「高级选项」（默认收起）里有：翻译完自动打开、线程数、跳过字体子集化、忽略缓存、清空缓存、分块翻译、扫描版 PDF、OCR 识别、翻译表格 / 图注、公式字体正则、自定义提示词、术语库（仅 AI 服务可用）。扫描件和超过 50 页的文件会自动勾选对应选项。界面只有一页，左栏底部可以切换浅色 / 夜晚主题；没有任何快捷键。

## 配置、缓存与日志

- 用户配置：`%USERPROFILE%\pdf2zh_gui_config.json`（macOS / Linux 为 `~/pdf2zh_gui_config.json`，可用 `PDF2ZH_CONFIG_FILE` 覆盖）。写入是原子的，保留 `.bak`；损坏的配置会改名为 `*.broken.json` 并尝试从 `.bak` 恢复。Windows 下 API 密钥由当前用户 DPAPI 加密保存，并尽量收紧文件 ACL；非 Windows 平台退化为 `b64:` 编码（不是加密）。
- 上传的临时 PDF：输出目录下 `uploads/`（只保留当前一个文件，替换时自动删除旧的）。
- 翻译缓存：`~/.cache/pdf2zh/cache.v1.db`（可用 `PDF2ZH_CACHE_DIR` 覆盖）；高级选项里的「清空缓存」可删除并重建。
- OCR 模型：首次使用时下载到 `~/.pdf2zh_ocr_models/`。
- babeldoc 缓存：`~/.cache/babeldoc/`。
- 日志：项目下 `logs/app.log`（只读时回退到可写数据目录的 `logs/`），按 2 MB × 3 轮转。

## 常见问题

**双击 start.bat 一闪而过 / 提示找不到 Python**：确认已安装 Python 3.10+ 且 `python` 在 PATH 中；在终端里运行 `start.bat` 可以看到错误信息，日志在 `logs/app.log`。

**提示端口 11224 被占用**：如果占用者是另一个正在运行的 pdf2zh，本次启动会把 PDF 转发过去并打开浏览器标签；否则请关闭占用端口的程序后重试。

**依赖安装失败**：检查网络；国内可先设置 pip 镜像（如 `pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple`），删除 `.venv` 后重新运行启动脚本。

**提示版面检测模型加载失败**：安装或修复 Microsoft Visual C++ 2015-2022 运行库（x64）后重试；确认 `assets\doclayout_yolo.onnx` 存在；仍失败时删除 `.venv` 重跑启动脚本。

**翻译到一半中断**：重新点「开始翻译」即可，已翻译的页面在 `~/.cache/pdf2zh/` 里，不会重复调用接口。

**不要了怎么卸载**：关闭服务后删除项目目录（含 `.venv`）；如需彻底清理，再删除 `~/pdf2zh_gui_config.json`、`~/.cache/pdf2zh`、`~/.cache/babeldoc`、`~/.pdf2zh_ocr_models`、`~/.config/PDFMathTranslate` 与输出目录即可。不再提供桌面版 / 安装包 / 卸载脚本。

## 开发者：依赖与本地补丁

- `requirements.in`：顶层依赖（不含 PyQt）；`requirements.txt` / `requirements-macos.txt`：锁定版本。启动脚本通过 `.venv/.deps-ok` 判断是否已安装依赖，修改依赖后删除 `.venv` 重新启动即可。
- 本地补丁版 `pdf2zh` 不在 requirements 中，以仓库 `vendor/pdf2zh` 为准；启动脚本每次运行都会调用 `scripts/sync_vendor.py` 同步到 `.venv` 的 site-packages 并做 import 冒烟。修改清单与升级方法见 `vendor/README.md`。
- 离线测试（用 `.venv` 里的 Python 运行，不需要联网）：

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

```sh
.venv/bin/python -m unittest discover -s tests -v
```

- 测试覆盖：页码范围/术语库/配置加密与原子写/缓存与网络策略、`translate_one` mock 流程、`friendly_error` 与连接测试、本地 HTTP 服务接口（上传/预览/配置/参数校验/任务完成与取消）。
- 版本号只在 `ui/version.py` 修改；不再有构建脚本、exe / dmg 打包或 GitHub Actions 发布流程。