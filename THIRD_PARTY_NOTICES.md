# 第三方组件与许可证说明

本项目根目录的 `LICENSE` 为 GNU Affero General Public License v3.0（AGPL-3.0）。项目包含并分发下列第三方组件，完整许可证文本随各组件在 `core/site-packages/<包名>.dist-info/licenses/` 中提供（PyInstaller 打包的 macOS 版本同样随包保留）。

| 组件 | 版本 | 许可证 | 说明 |
| --- | --- | --- | --- |
| pdf2zh（PDFMathTranslate） | 1.9.9 + 本地修改 | AGPL-3.0 | 翻译核心，本地补丁快照见 `vendor/pdf2zh`，上游 <https://github.com/Byaidu/PDFMathTranslate> |
| babeldoc | 0.2.33 | AGPL-3.0 | 版面/字体资产依赖（仅使用 `babeldoc.assets.assets`） |
| PyMuPDF | 1.26.7 | AGPL-3.0 或 Artifex 商业许可 | PDF 解析与渲染 |
| PyQt5 | 5.15.11 | GPL-3.0 | 桌面界面 |
| pikepdf | 9.7.0 | MPL-2.0 | PDF 修复与重写 |
| numpy | 2.4.2 | BSD-3-Clause 等 | 数值计算 |
| onnxruntime | 1.21.1 | MIT | 版面检测模型推理 |
| rapidocr_onnxruntime | 1.4.4 | Apache-2.0 | 扫描件 OCR |
| openai | 1.77.0 | Apache-2.0 | OpenAI 兼容接口客户端 |
| requests | 2.32.3 | Apache-2.0 | HTTP 请求 |
| Pillow | 11.2.1 | MIT-CMU | 图像处理 |
| pdfminer.six | 20250416 | MIT | PDF 文本布局解析 |
| peewee | 3.18.1 | MIT | 翻译缓存 SQLite ORM |
| fonttools | 4.57.0 | MIT | 字体子集化 |
| shapely | 2.1.0 | BSD-3-Clause | 几何计算 |
| tenacity | 9.1.2 | Apache-2.0 | 重试工具（转换器仍使用；翻译器已移除内层重试） |

其余间接依赖的版本与许可证见 `requirements.txt`、`requirements-macos.txt` 及 `core/site-packages/*.dist-info/METADATA`。

## 分发合规提示

- 若分发包含 `pdf2zh` / `babeldoc` / PyMuPDF（AGPL-3.0）与 PyQt5（GPL-3.0）的二进制发行包，需要同时提供对应源码或书面源码获取方式，并保留许可证与修改说明；`vendor/pdf2zh` 与 `vendor/README.md` 用于披露本地修改。
- 若需闭源或商业分发，请自行评估并取得 PyQt5、PyMuPDF 等组件的商业许可，或替换对应组件。