# vendor/pdf2zh —— 本地补丁版 pdf2zh 快照

本目录是 `core/site-packages/pdf2zh` 的版本控制快照。上游基线为 `pdf2zh 1.9.9`（`License-Expression: AGPL-3.0`，源码见 <https://github.com/Byaidu/PDFMathTranslate>），本仓库在此基线之上累积了本地修改。

`core/` 在 `.gitignore` 中，不能作为补丁来源；Windows / macOS 构建脚本都会先把本目录的 `*.py` 同步到运行环境的 `site-packages/pdf2zh`，再用嵌入式 Python 做 import 冒烟：

- Windows：`scripts/build_env.ps1` 的 Step 2.5
- macOS：`scripts/build_macos.sh`

## 本地修改摘要

| 文件 | 修改内容 |
| --- | --- |
| `cache.py` | 支持 `PDF2ZH_CACHE_DIR`；SQLite `busy_timeout=5000`；空/纯空白译文不入库；新增 `clear_cache()`、`cache_size_bytes()` |
| `config.py` | 支持 `PDF2ZH_CONFIG_DIR`；加载/保存时剔除并清理 `API_KEY`/`TOKEN`/`SECRET`/`PASSWORD` 字段；原子写入；坏配置保留 `.broken`；`set_translator_by_name` 不落盘敏感字段；兼容缺少 `envs` 的旧条目 |
| `translator.py` | 不再把敏感 env 写进库配置；空译文回退原文且不入缓存；Google 超长文本按约 4500 字符分块、Bing 按 900 字符分块；Bing sid/key/token 实例级缓存（TTL 600s，解析失败刷新重试）；移除 OpenAI 内层 100 次 tenacity 重试；修复 `OpenAIlikedTranslator` 未把自定义 prompt 传入父类导致缓存键漏 prompt 的问题 |
| `net_policy.py` | 新增 `cancel_check` 回调与模块级 `_sleep_cancelable`，取消时抛 `asyncio.CancelledError`；补丁只捕获 `Exception`，不再吞 `BaseException`；提示文案去掉具体设置页/预设名称 |
| `converter.py` | `vfont`/`vchar` 正则预编译并容错；线程池改为 converter 级复用并提供 `close()`；段落重试加 `stop_after_attempt(3)` |
| `high_level.py` | `chunk_size`/`chunk_delay` 在同一次解析/渲染流程内按页暂停；术语库值转义 `$`；请求超时显式设置；mono/dual 临时文件 + `fsync` + `os.replace` 原子落盘；异常/取消时关闭文档与设备；`_bundled_asset` 兼容 PyInstaller `_MEIPASS`/`Resources`；在线字体不写回远程默认路径 |
| `doclayout.py` | `_bundled_model_path` 兼容 PyInstaller `_MEIPASS`/`Resources` 布局 |
| `ocr_pipeline.py` | 新增 `lang_in` 参数，按源语言选择 RapidOCR recognition 模型；翻译前与循环中检查取消；mono/dual 原子写入 |
| `auto_glossary.py`、`output_util.py`、`pdfinterp.py`、`toc_fix.py` | 延续此前本地改写（自动术语、源 PDF 修复/页范围裁剪、PDF 解释器补丁、目录页还原），本次未重写 |

## 与上游升级的配合

1. 先取得上游新版本，与本目录逐文件 diff，确认上表每项改动是否仍需要。
2. 把合并后的 `pdf2zh/*.py` 写入本目录（不要只改 `core/`，否则下次构建会被覆盖）。
3. 运行 `core\runtime\python.exe -m unittest discover -s tests -v` 和 `py_compile`，再执行对应平台的构建脚本。

## 上游已知风险

- `babeldoc` 的 `high_level.py` 会顶层导入 `skimage.metrics`，但当前锁清单与运行时未安装 `scikit-image`。本应用只直接调用 `babeldoc.assets.assets`，不经过该导入链路；若后续启用 babeldoc 排版主流程，需要把 `scikit-image`（及其依赖 `scipy`）纳入锁清单并重新做打包验证。