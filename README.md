# pdf2zh 网页版

把 PDF 论文翻译成中文（或其他语言）的本地工具：后台是一个只监听 `127.0.0.1:11224` 的本地 HTTP 服务，界面在系统默认浏览器里打开。翻译核心基于 [PDFMathTranslate](https://github.com/Byaidu/PDFMathTranslate) 的本地补丁版（源码快照见 `vendor/pdf2zh`），不再使用 PyQt 桌面界面，也不打包 exe / dmg。

当前版本：**3.0**（版本号唯一来源是 `ui/version.py`）。

## 启动

需要本机已安装 **Python 3.10 或更高版本**（建议 3.12；Windows 从 python.org 安装时勾选 “Add python.exe to PATH”）。

- Windows：双击 `start.bat`，或在终端运行 `.\start.bat`。
- macOS / Linux：在终端运行 `./start.sh`。

脚本在前台运行，首次启动会：

1. 在项目同目录创建 `.venv` 虚拟环境（已存在则复用）；
2. 首次运行时用 `requirements.txt`（macOS 用 `requirements-macos.txt`）安装依赖，装完写入 `.venv/.deps-ok` 标记；
3. 调用 `scripts/sync_vendor.py` 把 `vendor/pdf2zh` 同步进虚拟环境的 site-packages；
4. 启动 `python -m ui.app`，监听 `http://127.0.0.1:11224/` 并自动用默认浏览器打开。

之后每次启动只同步 `vendor/pdf2zh` 并启动服务。按 `Ctrl+C` 或界面左栏底部「退出」可关闭服务；也可以在界面上点「退出」后直接关掉终端窗口。

不想自己装环境的话，可以直接让 Agent 帮忙：安装 Python 3.10+，然后在项目目录执行 `start.bat` / `start.sh` 按提示装完依赖即可。

强制重装依赖：删除 `.venv` 目录后重新运行启动脚本。手动安装步骤见 `INSTALL.md`。

## 界面与产品边界

界面只有一页：左栏参数面板（底部有「夜晚 / 白天」主题切换），右栏 PDF 预览。

- 文件：把**单个 PDF** 拖到右侧预览区即可加载（没有选择文件/文件夹按钮，不支持多文件，一次只保留一个文件；再次拖入会替换当前文件）。翻译进行中不能替换文件，需要先取消或等待完成。
- 翻译服务：只有 `Bing`、`Google`、`AI` 三个。`AI` 是 OpenAI 兼容接口，选它后在下方直接填写 API 地址 / API 密钥 / 模型（没有预设，没有独立弹窗），填完自动保存；「测试」用 `hello` 试翻一次。
- 语言与输出：源语言、目标语言、翻译页范围（全部 / 仅首页 / 前 5 页 / 自定义）；只输出纯译文单语版。翻译完成后点「打开译文」用系统默认程序打开，或点「输出文件夹」定位文件；也可以从界面触发浏览器下载。
- 高级选项（默认收起）：翻译完自动打开、线程数（1–16）、跳过字体子集化、忽略缓存、清空缓存、分块翻译（每块页数与暂停秒数）、扫描版 PDF、OCR 识别、翻译表格、翻译图注、公式字体正则、自定义提示词、术语库。提示词和术语库仅 AI 服务可用；术语库支持 `原文=译文`、TSV/CSV 导入（UTF-8）与导出。也可在开始翻译前点「预览首页」只翻第一页快速看效果（不会改写已保存的页面范围设置）。
- 预览：只预览源 PDF（按需渲染可见页、LRU 内存缓存约 160 MB），支持翻页、缩放、适应宽度、缩略图、全屏。
- 没有任何快捷键，没有 AI 问答页、设置页、历史记录、使用说明页，也没有 Zotero 集成。

## 翻译结果与本地数据

只生成单语版 `文件名-mono.pdf`。输出目录（可用 `PDF2ZH_OUTPUT_DIR` 覆盖）：

- Windows / Linux：项目目录可写时为项目下 `pdf2zh_files/`，只读时回退到 `%LOCALAPPDATA%\pdf2zh\pdf2zh_files\`（Linux 为 `~/.local/share/pdf2zh/pdf2zh_files/`）。
- macOS：`~/Library/Application Support/pdf2zh/pdf2zh_files/`。

| 数据 | 位置 | 说明 |
| --- | --- | --- |
| 上传的临时 PDF | 输出目录下 `uploads/` | 只保留当前一个文件，替换时自动删除旧的 |
| 翻译缓存 | `~/.cache/pdf2zh/cache.v1.db` | 可用 `PDF2ZH_CACHE_DIR` 覆盖；高级选项「清空缓存」可删除并重建；空译文不入库 |
| babeldoc 字体/资产缓存 | `~/.cache/babeldoc/` | 由 babeldoc 维护 |
| OCR 识别模型 | `~/.pdf2zh_ocr_models/` | 首次使用 OCR 时下载，随源语言选择对应模型 |
| 版面检测模型 | 项目下 `assets/doclayout_yolo.onnx` | 随仓库自带，离线可用 |
| 运行日志 | 项目下 `logs/app.log`（只读时回退到可写数据目录 `logs/`） | 2 MB × 3 轮转 |
| pdf2zh 库配置 | `~/.config/PDFMathTranslate/config.json`（`PDF2ZH_CONFIG_DIR` 可覆盖） | 只保存非敏感选项；`API_KEY`/`TOKEN`/`SECRET`/`PASSWORD` 不会写入或会被清理 |

## 翻译服务与配置安全

| 服务 | 需要密钥 | 说明 |
| --- | --- | --- |
| Bing | 否 | 免费网页翻译，国内可直连；长文本按 900 字符分块，sid 在实例内缓存 |
| Google | 否 | 免费网页翻译，需要能访问 Google；长文本按 4500 字符分块 |
| AI | 是 | OpenAI 兼容接口：填 Base URL、API Key、模型名，任何 OpenAI 兼容服务都走这里 |

用户配置保存在 `%USERPROFILE%\pdf2zh_gui_config.json`（macOS/Linux 为 `~/pdf2zh_gui_config.json`，可用 `PDF2ZH_CONFIG_FILE` 覆盖）：

- 写入采用临时文件 + `fsync` + `os.replace` 原子替换，写前保留 `.bak`；读取到损坏 JSON 时改名为 `*.broken.json` 并尝试从 `.bak` 恢复。
- Windows 下 API 密钥用当前用户 DPAPI 加密（`dpapi:` 前缀，`ctypes` 调用 crypt32，无额外依赖），并尽量用 `icacls` 收紧配置文件 ACL。
- macOS/Linux 没有 DPAPI，敏感字段退化为 `b64:` 可逆编码（仅避免明文显示，不等同加密）。

## 目录结构

```
pdf2zh-desktop/
├─ start.bat / start.sh                   前台启动脚本（创建 .venv、装依赖、同步 vendor、启动服务）
├─ app_paths.py                           统一的资源/可写目录/输出/日志/配置路径解析
├─ requirements.in                        顶层依赖（不锁版本，不含 PyQt）
├─ requirements.txt / requirements-macos.txt  锁定依赖清单
├─ ui/
│  ├─ app.py                              入口：日志、单实例、打开浏览器、前台运行
│  ├─ server.py                           本地 HTTP 服务（127.0.0.1:11224）与 API
│  ├─ web/                                浏览器界面（index.html / style.css / app.js / favicon.png）
│  ├─ config.py                           用户配置读写（原子写、DPAPI、备份）
│  ├─ services.py                         服务定义、语言/页面映射、连接测试
│  ├─ glossary.py                         术语库解析与导入归一化
│  ├─ translate_worker.py                 唯一的翻译流水线（translate_one / friendly_error）
│  └─ version.py                          版本号与标题
├─ vendor/pdf2zh/                         本地补丁版 pdf2zh 源码快照（上游 1.9.9 基线）
├─ scripts/sync_vendor.py                 把 vendor/pdf2zh 同步进当前 Python 环境并做 import 冒烟
├─ tests/                                 unittest 测试集（离线运行，不发起真实翻译请求）
├─ assets/                                版面模型、字体
├─ LICENSE / THIRD_PARTY_NOTICES.md       许可证与第三方组件说明
├─ CHANGELOG.md / README_EN.md / INSTALL.md
└─ .venv/                                 启动脚本创建的虚拟环境（git 忽略）
```

## 开发与测试

```powershell
# Windows
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

```sh
# macOS / Linux
.venv/bin/python -m unittest discover -s tests -v
```

- 修改本地补丁版 pdf2zh 时先改 `vendor/pdf2zh`，再运行 `.venv` 里的 `scripts/sync_vendor.py` 同步（启动脚本每次也会自动同步）。修改清单与升级方法见 `vendor/README.md`。
- 调整依赖：改 `requirements.in` 后重新生成 `requirements.txt` / `requirements-macos.txt`，删除 `.venv` 再运行启动脚本。
- 改版本号只需改 `ui/version.py`。
- 早期版本曾提供桌面版与 exe / dmg 打包，相关构建脚本、`.github` 工作流、启动器与 PyQt 依赖已在 3.0 网页版重构中移除。

## 隐私与许可

- 本软件没有遥测。翻译时会把 PDF 中提取的文本片段发送给所选服务：Bing / Google 的网页翻译接口，或你在 `AI` 里填写的 OpenAI 兼容服务地址；请自行确认服务条款与数据合规。
- 翻译缓存、输出文件、日志和配置均保存在本机，路径见上表；不再提供卸载脚本，删除项目目录、`.venv` 与上述用户数据目录即可清理。
- 项目以 AGPL-3.0 发布，详见 `LICENSE`、`THIRD_PARTY_NOTICES.md`；`pdf2zh` / `babeldoc` / PyMuPDF（AGPL-3.0）的源码与修改披露要求请一并遵守。

## 常见问题

- **端口 11224 被占用**：如果占用者是另一个正在运行的 pdf2zh，新窗口会把 PDF 转发过去并打开浏览器标签；否则请先关闭占用端口的程序再启动。
- **提示找不到 Python**：安装 Python 3.10+（推荐 3.12）并确保 `python` / `python3` 在 PATH 中；Windows 重新安装时勾选 “Add python.exe to PATH”。
- **首次启动很慢 / 依赖安装失败**：首次要下载数百 MB 依赖；检查网络后删除 `.venv` 重试。国内网络可先配置 pip 镜像源。
- **提示版面模型加载失败**：Windows 上安装或修复 Microsoft Visual C++ 2015-2022 运行库（x64）；确认 `assets/doclayout_yolo.onnx` 存在；仍失败时删除 `.venv` 重跑启动脚本。日志在 `logs/app.log`。
- **翻译中断 / 想清理缓存**：重新点「开始翻译」会复用 `~/.cache/pdf2zh/` 中已完成的段落；高级选项里有「清空缓存」。
- **扫描件识别模型在哪里**：首次使用 OCR 时下载到 `~/.pdf2zh_ocr_models/`；纯图片扫描件会自动勾选 OCR。