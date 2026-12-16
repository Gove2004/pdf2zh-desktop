# 安装与使用说明

## 直接运行（推荐）

1. 把整个 `pdf2zh-desktop` 文件夹解压到任意位置（路径里不要有中文和空格更稳妥）。
2. 双击 **`VC_redist.x64.exe`** 安装 Microsoft Visual C++ 运行库（版面检测模型需要；已装过可跳过）。
3. 双击 **`pdf2zh.vbs`**（或 `pdf2zh.bat`）启动，系统默认浏览器会自动打开界面（本地服务只监听 `127.0.0.1`，端口 8765 起）。也可以双击 `install.bat`：它会检查环境、补装 VC++ 运行库并在桌面创建「pdf2zh 桌面版」快捷方式。

不需要安装 Python，运行环境已经在 `core\runtime` 里。

## macOS

把整个项目文件夹拷到 Mac 上，双击 `pdf2zh.command`（首次运行需要系统有 Python 3.10+ 和网络：脚本会在 `~/.pdf2zh-desktop-venv` 创建虚拟环境并按 `requirements-macos.txt` 安装依赖，几分钟；以后每次直接启动）。若双击无反应，先在终端执行 `chmod +x pdf2zh.command`。不再提供 exe / dmg 安装包。

## 翻译一份 PDF

1. 在页面里点「选择文件」，或把 PDF 拖进页面。
2. 选翻译服务：
   - `Bing` / `Google`：免费，不用填密钥。
   - `AI`：OpenAI 兼容接口，在服务下拉框下方直接填写 API 地址、API 密钥、模型，填完自动保存。点右边的「测试」可以用 `hello` 试翻一次确认配置可用。
3. 选源语言、目标语言、翻译页范围、输出格式。
4. 点「开始翻译」。翻译完成后结果在程序目录的 `pdf2zh_files/` 下：
   - `文件名-mono.pdf` 纯译文
   - `文件名-dual.pdf` 双语对照
   - `文件名-side_by_side.pdf` 左右并排

「高级选项」（默认收起）里有：OCR 识别（纯图片扫描件）、扫描版 PDF 覆盖底图原文、翻译表格 / 图注、分块翻译、线程数、自定义提示词、术语库等。扫描件和超过 50 页的文件会自动勾选对应选项。

界面只有一页「翻译」，左栏底部可以切换浅色 / 夜晚主题、点「退出」关闭本地服务。关闭浏览器标签页不会停掉后台服务。

配置保存在 `%USERPROFILE%\pdf2zh_gui_config.json`，卸载前会自动备份。

## 常见问题

**双击没反应 / 闪退**：打开 `logs/` 目录看最新的 `startup_*.log`；或双击 `diagnostic.bat` 生成诊断报告（会汇总运行时、依赖、配置、最近日志）。

**提示版面检测模型加载失败**：运行 `VC_redist.x64.exe` 后重启；确认 `assets\doclayout_yolo.onnx` 存在。

**翻译到一半中断**：重新点「开始翻译」即可，已翻译的页面在 `cache/` 里，不会重复调用接口。

**浏览器没有自动打开**：手动访问 `http://127.0.0.1:8765/`。

**不要了怎么卸载**：双击 `uninstall.bat`。它会先把 `pdf2zh_files/` 和用户配置备份到 `%USERPROFILE%\pdf2zh_backup_日期`，再删除程序文件。

## 开发者：重建运行环境

需要 64 位 Python 3.12（带 pip）和一份 `pdf2zh-desktop` 源码包：

```powershell
pwsh -File scripts\build_env.ps1 -PythonExe "C:\Python312\python.exe"
```

- `requirements.in`：顶层依赖；`requirements.txt`：锁定版本（与 `core\site-packages` 实际内容一致）；`requirements-macos.txt`：macOS 构建用（无 macOS wheel 的几个包换成可用版本或源码构建）。
- 脚本按 `requirements.txt` 安装到 `core\site-packages`，再用 `core\runtime\python.exe` 生成 `config\app.json`。
- `core\runtime` 缺失时加 `-RuntimeZip python-3.12.x-embed-amd64.zip`。
- 版本号只在 `ui\version.py` 改；改完跑一次 `core\runtime\python.exe scripts\gen_app_json.py`。