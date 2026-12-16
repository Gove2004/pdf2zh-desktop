# pdf2zh 桌面版

把 PDF 论文翻译成中文（或其他语言）的本地工具。基于 [PDFMathTranslate](https://github.com/Byaidu/PDFMathTranslate) 的翻译库（`core/site-packages/pdf2zh`，带本地修改），界面是本地 HTTP 服务 + 浏览器页面（Python 标准库 `http.server`，不依赖 PyQt 等 GUI 框架）。

当前版本：**2.3.44**（版本号唯一来源是 `ui/version.py`）。

## 界面

![界面](assets/icon.png)

启动后会在系统默认浏览器里打开本地页面（只监听 `127.0.0.1`，端口从 8765 起自动选择）。页面只有**翻译**一页：左栏参数面板（底部有「夜晚 / 白天」主题切换和「退出」），右栏 PDF 预览。

- 文件：选文件 / 选文件夹 / 清空，也可以直接把 PDF 拖进页面；文件会上传到本地服务的 `pdf2zh_files/uploads/`，点「清空」时一并删除。
- 翻译服务：只有 `Bing`、`Google`、`AI` 三个。`AI` 就是 OpenAI 兼容接口，选它之后在下方直接填 API 地址 / API 密钥 / 模型，填完自动保存，没有独立弹窗，也没有预设。
- 语言、页面、输出：源语言、目标语言、翻译页范围（全部 / 仅首页 / 前 5 页 / 自定义）、输出格式（仅翻译版 / 双语交替 / 双语并排 / 全部格式）。
- 高级选项（默认收起）：翻译完自动打开、线程数、跳过字体子集化、忽略缓存、分块翻译、扫描版 PDF、OCR 识别、翻译表格、翻译图注、公式字体正则、自定义提示词、术语库（提示词和术语库都直接内嵌编辑，支持导入/导出）。
- 预览：服务端用 PyMuPDF 渲染页面，浏览器懒加载显示；支持翻页、缩放、适应宽度、缩略图、全屏。

界面没有任何快捷键，没有 AI 问答页和设置页。

## 翻译结果

输出在程序目录的 `pdf2zh_files/` 下，按输出格式生成：

- `文件名-mono.pdf`：纯译文
- `文件名-dual.pdf`：双语对照
- `文件名-side_by_side.pdf`：左右并排

翻译缓存写在 `cache/`，中断后重新翻译会从缓存继续。

## 使用翻译服务

| 服务 | 需要密钥 | 说明 |
| --- | --- | --- |
| Bing | 否 | 免费网页翻译，国内可直连 |
| Google | 否 | 免费网页翻译，需要能访问 Google |
| AI | 是 | OpenAI 兼容接口：填 Base URL、API Key、模型名，任何 OpenAI 兼容服务都走这里 |

用户配置保存在 `%USERPROFILE%\pdf2zh_gui_config.json`，其中 API 密钥是 base64 编码后存放的（不是加密，只用于避免明文显示）。

## 目录结构

```
pdf2zh-desktop/
├─ pdf2zh.exe                             轻量启动器 exe（用 core\runtime\pythonw.exe 启动 _launcher.py）
├─ pdf2zh.vbs / pdf2zh.bat                启动入口（无控制台窗口）
├─ _launcher.py                           启动器：设置 DLL 搜索路径，导入 ui.app
├─ ui/
│  ├─ app.py                              入口：启动本地服务、打开浏览器、单实例转发
│  ├─ server.py                           HTTP 服务 + API（配置、上传、渲染、翻译任务、下载/打开输出）
│  ├─ web/                                index.html + style.css + app.js（浅色 / 夜晚主题）
│  ├─ config.py                           用户配置读写（pdf2zh_gui_config.json）
│  ├─ version.py                          版本号唯一来源
│  └─ translate_worker.py                 唯一的翻译流水线（模型加载、翻译、排版、裁剪输出）
├─ core/runtime/                          嵌入式 Python 3.12（64 位）
├─ core/site-packages/                    锁定版本的依赖 + 带本地修改的 pdf2zh 库
├─ assets/                                图标、版面模型 doclayout_yolo.onnx、字体
├─ config/app.json                        构建时生成（版本信息）
├─ scripts/                               build_env.ps1（装依赖 + 生成 app.json）、gen_app_json.py、
│                                         build_launcher_exe.ps1 + win_launcher.py（构建 pdf2zh.exe）、build_macos.sh（macOS 打 DMG）
├─ requirements.in / requirements.txt     顶层依赖 / 锁定版本（macOS 用 requirements-macos.txt）
├─ pdf2zh.spec                            macOS 的 PyInstaller 打包配置
├─ diagnostic.bat                         系统诊断（生成报告）
├─ install.bat / uninstall.bat            安装（VC++ 运行库 + 快捷方式）/ 卸载
└─ pdf2zh_files/ logs/ cache/             运行时生成：输出与上传临时文件、启动日志、翻译缓存
```

## 开发与构建

- 运行时是 `core/runtime/python.exe`（embedded 3.12，没有 pip）。`python312._pth` 只包含 runtime 与 `../site-packages`，`_launcher.py` 会把自己的目录加进 `sys.path` 以便 `import ui`。
- 改版本号：只改 `ui/version.py`，然后跑 `core\runtime\python.exe scripts\gen_app_json.py` 更新 `config/app.json`。
- 重建依赖（Windows）：先用 `requirements.in` 调整顶层依赖并更新 `requirements.txt`，再用构建机上有 pip 的 64 位 Python 3.12 执行：

```powershell
pwsh -File scripts\build_env.ps1 -PythonExe "C:\Python312\python.exe"
```

脚本会按 `requirements.txt` 把依赖装到 `core\site-packages`，并生成 `config/app.json`。`core\runtime` 缺失时可加 `-RuntimeZip <python-3.12.x-embed-amd64.zip>` 解压。

- 重建 `pdf2zh.exe`（Windows 启动器 exe，需装有 PyInstaller 的 Python 3.11+）：

```powershell
pwsh -File scripts\build_launcher_exe.ps1 -PythonExe "D:\python\python\python.exe"
```

- macOS 安装包（必须在 macOS 上构建，Windows 不能交叉编译）：`bash scripts/build_macos.sh`，脚本会创建虚拟环境、安装依赖、用 `pdf2zh.spec` 打包 `pdf2zh.app` 并生成 `dist/pdf2zh-desktop-<版本>-macos-<架构>.dmg`。
- GitHub Actions 打 macOS 安装包（不用自己有 Mac）：`.github/workflows/build-macos.yml` 会在 GitHub 的 macOS 运行器上分别打 Apple Silicon（arm64）和 Intel（x86_64）两个 `.dmg`。把项目推到 GitHub 后，在仓库 Actions 页面选「Build macOS installer」→ Run workflow，跑完在该次运行的 Artifacts 里下载 `pdf2zh-macos-arm64` / `pdf2zh-macos-x86_64`；推送 `v*` 标签时还会自动挂到 GitHub Release。仓库只需提交源码与 `assets/`，`core/`、`pdf2zh.exe`、`VC_redist.x64.exe` 等已被 `.gitignore` 排除。

## 常见问题

- **双击没反应 / 闪退**：看 `logs/startup_*.log` 最新一份；或双击 `diagnostic.bat` 生成诊断报告。
- **浏览器没有自动打开**：手动访问 `http://127.0.0.1:8765/`（端口被占用时依次顺延到 8794，可看 `logs/startup_*.log`）。
- **退出程序**：点左栏底部「退出」（关闭本地服务）；只关浏览器标签页不会停掉后台服务。
- **提示版面模型加载失败**：安装 `VC_redist.x64.exe`（或运行 `install.bat`）后重启；确认 `assets/doclayout_yolo.onnx` 存在。
- **翻译中断**：重新点「开始翻译」即可，已翻译部分走 `cache/` 不会重复计费。