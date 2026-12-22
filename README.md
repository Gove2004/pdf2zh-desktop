# pdf2zh 桌面版

把 PDF 论文翻译成中文（或其他语言）的 Windows / macOS 桌面工具。基于 [PDFMathTranslate](https://github.com/Byaidu/PDFMathTranslate) 的翻译库（本地补丁版，源码快照见 `vendor/pdf2zh`），界面用 PyQt5 重写。

当前版本：**3.0**（版本号唯一来源是 `ui/version.py`）。

## 界面与产品边界

![界面](assets/icon.png)

界面只有**翻译**页：左栏参数面板（底部有「夜晚 / 白天」主题切换），右栏 PDF 预览。

- 文件：把单个 PDF 拖到右侧预览区即可加载并翻译（没有选择文件/文件夹按钮，不支持多文件）。翻译中再拖入新 PDF 会先取消当前任务，结束后自动切换到新文件。
- 翻译服务：只有 `Bing`、`Google`、`AI` 三个。`AI` 是 OpenAI 兼容接口，选它后在下方直接填写 API 地址 / API 密钥 / 模型（没有预设，没有独立弹窗）；「测试」用 `hello` 试翻一次，不改变正在进行的翻译任务。
- 语言与输出：源语言、目标语言、翻译页范围（全部 / 仅首页 / 前 5 页 / 自定义）；只输出纯译文单语版。
- 高级选项（默认收起）：翻译完自动打开、线程数、跳过字体子集化、忽略缓存、清空缓存、分块翻译、扫描版 PDF、OCR 识别、翻译表格、翻译图注、公式字体正则、自定义提示词、术语库。提示词和术语库仅 AI 服务可用；术语库支持 `原文=译文`、TSV/CSV 导入（上限 1 MB、仅 UTF-8、拒绝符号链接）与导出（覆盖前确认）。
- 预览：独立后台渲染线程，按需渲染可见页、LRU 按内存字节预算淘汰（默认约 180 MB，可用 `PDF2ZH_PREVIEW_CACHE_MB` 调整），支持翻页、缩放、适应宽度、后台生成缩略图、全屏。翻译完成后右栏自动预览生成的译文。
- 没有任何快捷键，没有 AI 问答页、设置页、历史记录、使用说明页，也没有 Zotero 集成。

## 翻译结果与本地数据

只生成单语版：

- `文件名-mono.pdf`：纯译文

输出目录按平台选择可写位置（可用环境变量覆盖）：

- Windows：安装目录可写时为安装目录下 `pdf2zh_files/`；安装在 `Program Files` 等只读位置时回退到 `%LOCALAPPDATA%\pdf2zh\pdf2zh_files\`（`PDF2ZH_OUTPUT_DIR` 可覆盖）。
- macOS：`~/Library/Application Support/pdf2zh/pdf2zh_files/`，不写 `.app` 包体，也不依赖当前工作目录。

其余本地数据：

| 数据 | 位置 | 说明 |
| --- | --- | --- |
| 翻译缓存 | `~/.cache/pdf2zh/cache.v1.db` | 可用 `PDF2ZH_CACHE_DIR` 覆盖；界面「清空缓存」可删除并重建；空译文不入库 |
| babeldoc 字体/资产缓存 | `~/.cache/babeldoc/` | 由 babeldoc 维护 |
| OCR 识别模型 | `~/.pdf2zh_ocr_models/` | 首次使用 OCR 时下载，随语言选择对应模型 |
| 版面检测模型 | 安装目录 `assets/doclayout_yolo.onnx` | 随包自带，离线可用 |
| 启动与运行日志 | 安装目录 `logs/`（只读时回退可写数据目录 `logs/`） | `startup_*.log` 保留最近 10 份；`app.log` 按 2 MB × 3 轮转，包含翻译会话记录 |
| pdf2zh 库配置 | `~/.config/PDFMathTranslate/config.json`（`PDF2ZH_CONFIG_DIR` 可覆盖） | 只保存非敏感服务选项；`API_KEY`/`TOKEN`/`SECRET`/`PASSWORD` 不会写入或会被清理 |

## 翻译服务与配置安全

| 服务 | 需要密钥 | 说明 |
| --- | --- | --- |
| Bing | 否 | 免费网页翻译，国内可直连；长文本按 900 字符分块，sid 在实例内缓存 |
| Google | 否 | 免费网页翻译，需要能访问 Google；长文本按 4500 字符分块 |
| AI | 是 | OpenAI 兼容接口：填 Base URL、API Key、模型名，任何 OpenAI 兼容服务都走这里 |

用户配置保存在 `%USERPROFILE%\pdf2zh_gui_config.json`（macOS 为 `~/pdf2zh_gui_config.json`，可用 `PDF2ZH_CONFIG_FILE` 覆盖）：

- 写入采用临时文件 + `fsync` + `os.replace` 原子替换，写前保留 `.bak`；读取到损坏 JSON 时改名为 `*.broken.json` 并尝试从 `.bak` 恢复。
- Windows 下 API Key 等敏感字段用当前用户 DPAPI 加密（`dpapi:` 前缀，`ctypes` 调用 crypt32，无额外依赖），并尽量用 `icacls` 把配置文件 ACL 收紧到当前用户。
- macOS/Linux 没有 DPAPI，敏感字段退化为 `b64:` 可逆编码（仅避免明文显示，不等同加密）；正式发布建议接入系统钥匙串（尚未实现）。

## 目录结构

```
pdf2zh-desktop/
├─ pdf2zh.exe                             轻量启动器 exe（用 core\runtime\pythonw.exe 启动 _launcher.py）
├─ pdf2zh.vbs / pdf2zh.bat                启动入口（无控制台窗口）
├─ _launcher.py                           启动器：DLL/Qt 插件路径、日志轮转、导入 ui.app
├─ app_paths.py                           统一的资源/可写目录/输出/日志/配置路径解析
├─ ui/                                    界面与流水线
│  ├─ app.py                              QApplication、单实例（按用户隔离）、异常钩子
│  ├─ main_window.py                      主窗口：左参数面板 + 右 PDF 预览
│  ├─ theme.py                            浅色 / 夜晚主题
│  ├─ config.py                           用户配置读写（原子写、DPAPI、备份）
│  ├─ services.py                         服务定义、语言/页面映射、连接测试线程
│  ├─ glossary.py                         术语库解析与导入归一化
│  ├─ translate_worker.py                 唯一的翻译流水线
│  └─ pages/                              preview / translate_page / service_panel
├─ vendor/pdf2zh/                         本地补丁版 pdf2zh 源码快照（上游 1.9.9 基线）
├─ tests/                                 unittest 测试集（离屏 Qt，无需新依赖）
├─ assets/                                图标（含 AppIcon.icns）、版面模型、字体
├─ config/app.json                        构建时按 ui/version.py 生成
├─ scripts/                               build_env.ps1、build_launcher_exe.ps1、gen_app_json.py、
│                                         build_macos.sh、diag_summary.py、verify_release.py 等
├─ pdf2zh.spec                            macOS 的 PyInstaller 打包配置
├─ LICENSE / THIRD_PARTY_NOTICES.md       许可证与第三方组件说明
├─ CHANGELOG.md                           更新日志
├─ diagnostic.bat                         系统诊断（版本、脱敏配置、目录占用、最近日志）
├─ install.bat / uninstall.bat            安装（提权 + VC++ + 快捷方式 + 清单）/ 卸载（备份后清理）
└─ core/runtime/、core/site-packages/    构建出的运行时与依赖（.gitignore 排除）
```

## 开发与构建

- 运行时是 `core/runtime/python.exe`（嵌入式 3.12，没有 pip）。`python312._pth` 只包含 runtime 与 `../site-packages`，`_launcher.py` 会把自己的目录加进 `sys.path`。
- 改版本号：只改 `ui/version.py`，然后运行 `core\runtime\python.exe scripts\gen_app_json.py` 更新 `config/app.json`。
- 运行测试（离线，不需要新装依赖）：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
core\runtime\python.exe -m unittest discover -s tests -v
core\runtime\python.exe scripts\verify_release.py
```

- 本地补丁版 `pdf2zh` 以 `vendor/pdf2zh` 为准：`scripts\build_env.ps1` 与 `scripts\build_macos.sh` 会在安装依赖后把 `vendor/pdf2zh/*.py` 同步进 `core/site-packages/pdf2zh`（或当前 Python 的 site-packages）并做 import 冒烟。修改核心时请先改 `vendor/pdf2zh`（或改完立即同步），不要只改被 gitignore 的 `core/`。修改清单与升级方法见 `vendor/README.md`。
- 重建依赖（Windows）：先用 `requirements.in` 调整顶层依赖并更新 `requirements.txt`，再用构建机上有 pip 的 64 位 Python 3.12 执行：

```powershell
pwsh -File scripts\build_env.ps1 -PythonExe "C:\Python312\python.exe"
```

脚本会按 `requirements.txt` 装到 `core\site-packages`，同步 `vendor/pdf2zh` 并生成 `config/app.json`；`core\runtime` 缺失时可加 `-RuntimeZip <python-3.12.x-embed-amd64.zip>`。`requirements.txt` 与 `requirements-macos.txt` 的共享包版本由 `scripts/verify_release.py` 校验（允许 `opencv-python-headless` 与 Windows 专属的 `PyQt5-Qt5` 不同）；目前未附 wheel 哈希，离线环境无法生成/验证。

- 重建 `pdf2zh.exe`（Windows 启动器 exe，需装有 PyInstaller 的 Python 3.11+）：

```powershell
pwsh -File scripts\build_launcher_exe.ps1 -PythonExe "D:\python\python\python.exe"
```

- macOS 安装包（必须在 macOS 上构建，Windows 不能交叉编译）：`bash scripts/build_macos.sh`。脚本会建虚拟环境、安装依赖、同步 `vendor/pdf2zh`、生成 `app.json`、跑测试、用 `pdf2zh.spec` 打包 `pdf2zh.app` 并生成 `dist/pdf2zh-desktop-<版本>-macos-<架构>.dmg` 与 `.sha256`。正式发布可设置 `MACOS_SIGN_IDENTITY`（Developer ID Application）与 `NOTARY_PROFILE`（notarytool keychain profile）启用签名/公证；未设置时退回 ad-hoc 签名。
- GitHub Actions：
  - `.github/workflows/build-macos.yml`：在 macOS 运行器上分别打 Apple Silicon（arm64）和 Intel（x86_64）`.dmg`，跑测试与 `verify_release.py`，上传 `.dmg` + `.sha256`；推送 `v*` 标签时挂到 GitHub Release。
  - `.github/workflows/ci.yml`：Windows / macOS 单测（离屏 Qt）、`verify_release.py` 与 Windows 启动器构建。
  - 仅本地提交不会触发任何工作流；本仓库的 Action 目前仍按主版本标签引用（离线环境无法校验 commit SHA）。

## 隐私与许可

- 本软件没有遥测。翻译时会把 PDF 中提取的文本片段发送给所选服务：Bing / Google 的网页翻译接口，或你在 `AI` 里填写的 OpenAI 兼容服务地址；请自行确认服务条款与数据合规。
- 翻译缓存、输出文件、日志和配置均保存在本机，路径见上表；卸载脚本会先备份配置与输出，再清理本程序创建的缓存/日志/模型目录。
- 项目以 AGPL-3.0 发布，详见 `LICENSE`、`THIRD_PARTY_NOTICES.md`；`pdf2zh` / `babeldoc` / PyMuPDF（AGPL-3.0）与 PyQt5（GPL-3.0）的源码与修改披露要求请一并遵守。

## 常见问题

- **双击没反应 / 闪退**：看 `logs/startup_*.log` 最新一份和 `logs/app.log`；或双击 `diagnostic.bat` 生成诊断报告（含版本、脱敏配置、目录占用与最近日志）。
- **提示版面模型加载失败**：安装 `VC_redist.x64.exe`（或运行 `install.bat`）后重启；确认 `assets/doclayout_yolo.onnx` 存在。
- **翻译中断 / 想清理缓存**：重新点「开始翻译」会复用 `~/.cache/pdf2zh/` 中已完成的段落；高级选项里有「清空缓存」。
- **扫描件识别模型在哪里**：首次使用 OCR 时下载到 `~/.pdf2zh_ocr_models/`；纯图片扫描件会自动勾选 OCR。