# -*- coding: utf-8 -*-
"""翻译流水线 —— 全项目唯一一份。

界面层（ui/pages/translate_page.py）只负责收集参数，具体流程都在这里：

    源文件修复/复制 → 版面模型(worker 线程内按需加载) → 网络策略
    → 自动术语提取 → [OCR 扫描件管线 | 普通流水线(可分块)]
    → 目录页排版还原 → 页码范围裁剪

对外提供：
    TranslateWorker       单文件翻译线程
    get_translator_class  按类名取翻译器
    parse_page_range      解析 "1-5, 8" 这样的页码范围
"""
import asyncio
import logging
import os
import re
import shutil
import threading
import time
import traceback
from pathlib import Path

import fitz  # PyMuPDF
from PyQt5.QtCore import QThread, pyqtSignal

import app_paths

# 工作线程栈大小：翻译大文档时 PDF 解析递归较深，子线程默认栈（约 1MB）余量不足。
# 栈是虚拟地址预留，不实际占用物理内存。
WORKER_STACK_SIZE = 64 * 1024 * 1024

# 默认产出目录（Windows 便携目录可写时仍是程序目录/pdf2zh_files；
# macOS 或只读安装目录回退到用户数据目录）
OUTPUT_DIR = Path(app_paths.output_dir())
ASSET_DIR = str(app_paths.asset_dir())

_log = logging.getLogger("pdf2zh.session")


class LayoutModelError(RuntimeError):
    """AI 版面检测模型加载失败。没有它译文会出现分栏错乱、压图、页眉被翻，所以直接停下说明原因。"""


def _layout_model_error(e):
    return LayoutModelError(
        f"AI 版面检测模型没有加载成功（{e}）。\n"
        "没有它，译文会出现左右两栏拼成一段、文字压到图表上、页眉页脚也被翻译等问题，所以本次没有翻译。\n"
        "解决办法：① 双击安装目录里的 VC_redist.x64.exe，安装（或选「修复」）Microsoft VC++ 运行库，"
        "重启电脑后再打开软件；② 把安装包完整重新解压一遍（确认 assets 文件夹里有 doclayout_yolo.onnx）。\n"
        "如果仍然不行，请把安装目录 logs 文件夹里最新的 startup 日志发到 GitHub issue，我们来看。")


def get_translator_class(name: str):
    """按类名取翻译器（延迟导入，避免启动时加载整个 translator 模块）。"""
    try:
        from pdf2zh import translator as _tr
        return getattr(_tr, name, None)
    except Exception as e:
        print(f"Warning: Failed to load translator {name}: {e}")
        return None


def parse_page_range(text: str, page_count: int | None = None):
    """解析 "1-5, 8, 10-12" → 0 起始页码列表。

    非法格式、0/负数、终点小于起点、超过文档页数都抛 ValueError，禁止静默回退到全文。
    """
    text = (text or "").strip()
    if not text:
        return []
    pages = set()
    for raw in text.replace("，", ",").split(","):
        part = raw.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d+)\s*(?:-\s*(\d+))?", part)
        if not m:
            raise ValueError(f"页码范围格式不正确：{part}")
        start = int(m.group(1))
        end = int(m.group(2) or start)
        if start < 1 or end < start:
            raise ValueError(f"页码范围应从 1 开始且终点不小于起点：{part}")
        if end - start > 100000:
            raise ValueError("页码范围过大")
        pages.update(range(start - 1, end))
    if page_count is not None:
        bad = [p + 1 for p in sorted(pages) if p >= page_count]
        if bad:
            shown = "、".join(str(b) for b in bad[:5])
            more = " 等" if len(bad) > 5 else ""
            raise ValueError(f"页码超出范围：PDF 共 {page_count} 页，无效页码：{shown}{more}")
    return sorted(pages)


def _same_file(a: str, b: str) -> bool:
    try:
        return os.path.exists(b) and os.path.samefile(a, b)
    except Exception:
        return os.path.abspath(a).lower() == os.path.abspath(b).lower()


def _pick_output_base(output: Path, filename: str, file_path: str) -> str:
    """输出重名时改成 name(1)、name(2)…；判断时看本次会写的全部文件。"""
    if not (output / f"{filename}.pdf").exists() or _same_file(file_path, str(output / f"{filename}.pdf")):
        return filename
    suffixes = ("", "-mono")
    n = 0
    while True:
        base = filename if n == 0 else f"{filename}({n})"
        if not any((output / f"{base}{s}.pdf").exists() for s in suffixes):
            return base
        n += 1


def _copy_source(src: str, dst: str) -> None:
    """复制原文到输出目录：只复制内容，不带只读等文件属性。"""
    shutil.copyfile(src, dst)


def _load_model(emit):
    """加载 AI 版面检测模型（只在 worker 线程里调用，不阻塞首屏）。"""
    try:
        from pdf2zh.doclayout import ModelInstance, DocLayoutModel
    except Exception as e:
        raise _layout_model_error(e) from e
    if ModelInstance.value is None:
        emit(0, "正在加载 AI 布局检测模型…")
        try:
            ModelInstance.value = DocLayoutModel.load_available()
        except (Exception, SystemExit) as e:
            raise _layout_model_error(e) from e
    return ModelInstance.value


def translate_one(params: dict, emit, cancelled, net_state_cb=None) -> dict:
    """翻译单个文件，只产出纯译文单语版。返回 {"mono": path}。

    emit(percent, desc) 用于上报进度；cancelled() 返回是否已请求取消；
    net_state_cb(state) 供 worker 在异常时读取真实的网络错误状态。
    """
    from pdf2zh import net_policy
    from pdf2zh.output_util import ensure_resaveable_pdf, crop_to_pages

    translator_cls = params["translator"]
    file_path = params["file_path"]
    lang_from = params["lang_from"]
    lang_to = params["lang_to"]
    envs = params.get("envs") or {}
    pages = params.get("pages")
    output = Path(params.get("output_dir") or app_paths.output_dir())
    output.mkdir(parents=True, exist_ok=True)
    started_at = time.monotonic()
    _log.info(
        "翻译开始：文件=%s，服务=%s，语言=%s→%s，页数=%s，线程=%s，OCR=%s，分块=%s/%s",
        os.path.basename(file_path), getattr(translator_cls, "name", ""),
        lang_from, lang_to,
        "全部" if pages is None else pages,
        params.get("threads", 4),
        bool(params.get("ocr_mode")),
        bool(params.get("chunk_enabled")), params.get("chunk_size", 50),
    )

    cancellation_event = asyncio.Event()
    if cancelled():
        cancellation_event.set()

    try:
        net_state = net_policy.install(
            cancellation_event=cancellation_event,
            service=getattr(translator_cls, "name", ""),
            cancel_check=cancelled,
        )
    except Exception as e:
        raise RuntimeError(f"翻译网络策略初始化失败：{e}") from e
    if net_state_cb is not None:
        net_state_cb(net_state)

    # 核心入口也校验加密/损坏文件，避免绕过界面时静默产出空白译文
    try:
        _src_doc = fitz.open(file_path)
        try:
            if _src_doc.is_encrypted:
                raise RuntimeError("PDF 文件已加密，无法翻译")
            if _src_doc.page_count < 1:
                raise RuntimeError("PDF 文件没有可翻译的页面")
        finally:
            _src_doc.close()
    except RuntimeError:
        raise
    except Exception as e:
        raise RuntimeError(f"PDF 文件可能已损坏：{e}") from e

    model = _load_model(emit)
    if cancelled():
        raise asyncio.CancelledError()
    emit(0, "AI 布局检测已启用")

    filename = os.path.splitext(os.path.basename(file_path))[0]
    base = _pick_output_base(output, filename, file_path)
    file_raw = output / f"{base}.pdf"
    if not _same_file(file_path, str(file_raw)):
        _copy_source(file_path, str(file_raw))
        if ensure_resaveable_pdf(str(file_raw)):
            emit(0, "这份 PDF 内部有损坏的数据，已自动修复，继续翻译…")

    file_mono = output / f"{base}-mono.pdf"
    file_dual = output / f"{base}-dual.pdf"

    def on_progress(t):
        if cancelled():
            cancellation_event.set()
            return
        desc = getattr(t, "desc", "") or "翻译中…"
        total = getattr(t, "total", 0) or 0
        emit(int(t.n / total * 100) if total else 0, desc)

    # ── 扫描件（纯图片 PDF）：OCR → 分区 → 整段翻译 → 渲染，独立管线 ──
    if params.get("ocr_mode"):
        from pdf2zh.ocr_pipeline import ScannedPdfTranslator
        emit(0, "正在 OCR 识别…")
        tr_inst = translator_cls(lang_in=lang_from, lang_out=lang_to,
                                 model=params.get("model_name") or "", envs=envs)
        mono_p, dual_p = ScannedPdfTranslator(
            file_path=str(file_raw), output_dir=str(output), pages=pages,
            lang_out=lang_to, translator=tr_inst, layout_model=model,
            status_cb=lambda m: emit(0, m),
            progress_cb=lambda c, t: emit(int(c / t * 100) if t else 0, f"扫描件翻译… {c}/{t}"),
            is_cancelled=cancelled, asset_dir=ASSET_DIR, lang_in=lang_from,
        ).translate()
        if cancelled():
            raise asyncio.CancelledError()
        if net_state.aborted:
            raise RuntimeError(net_state.abort_reason or "翻译服务返回永久性错误")
        if net_state.mostly_failed:
            raise RuntimeError(net_state.network_failure_message)
        if dual_p and os.path.exists(dual_p) and os.path.abspath(dual_p) != os.path.abspath(mono_p):
            try:
                os.remove(dual_p)
            except OSError:
                pass
        if not mono_p or not os.path.exists(mono_p):
            raise RuntimeError("翻译完成但未生成输出文件")
        _log.info("OCR 翻译完成：%s，耗时 %.1fs，失败段=%d",
                  os.path.basename(mono_p), time.monotonic() - started_at, net_state.failed_count)
        emit(100, "翻译完成")
        return {"mono": mono_p}

    from pdf2zh.high_level import translate
    
    base_param = {
        "files": [str(file_raw)],
        "lang_in": lang_from,
        "lang_out": lang_to,
        "service": translator_cls.name,
        "output": output,
        "thread": params.get("threads", 4),
        "callback": on_progress,
        "cancellation_event": cancellation_event,
        "envs": envs,
        "prompt": params.get("prompt"),
        "skip_subset_fonts": params.get("skip_subset_fonts", False),
        "ignore_cache": params.get("ignore_cache", False),
        "vfont": params.get("vfont", ""),
        "model": model,
        "scan_mode": params.get("scan_mode", False),
        "translate_tables": params.get("translate_tables", False),
        "translate_figures": params.get("translate_figures", False),
        "glossary": params.get("glossary") or {},
        "chunk_size": 0,
        "chunk_delay": 0,
    }

    # 自动术语：翻译前通读全文抽样，抽出对照表与手工术语库合并（手工优先）
    if params.get("auto_glossary"):
        if cancelled():
            raise asyncio.CancelledError()
        try:
            from pdf2zh import auto_glossary as _ag
            inst = translator_cls(lang_in=lang_from, lang_out=lang_to, model="", envs=envs)
            doc = fitz.open(str(file_raw))
            try:
                auto = _ag.extract(doc, inst, lang_from, lang_to,
                                   status_cb=lambda m: emit(0, m))
            finally:
                doc.close()
            if cancelled():
                raise asyncio.CancelledError()
            if auto:
                base_param["glossary"] = _ag.merge(auto, params.get("glossary") or {})
        except asyncio.CancelledError:
            raise
        except Exception as e:
            _log.warning("自动术语提取跳过: %s", e)

    # ── 翻译主体：在单次解析/渲染流程内分块暂停（不再每块重解析整篇）──
    if params.get("chunk_enabled"):
        base_param["chunk_size"] = max(1, int(params.get("chunk_size", 50)))
        base_param["chunk_delay"] = max(0, int(params.get("chunk_delay", 10)))
    base_param["pages"] = pages
    translate(**base_param)

    if cancelled():
        raise asyncio.CancelledError()
    if net_state.aborted:
        raise RuntimeError(net_state.abort_reason or "翻译服务返回永久性错误")

    # 大面积段落失败（服务不通/Key 失效）→ 绝不能当成功交付
    if net_state.mostly_failed:
        raise RuntimeError(net_state.network_failure_message)

    if not file_mono.exists():
        raise RuntimeError("翻译完成但未生成输出文件")

    # ── 目录页排版还原 ──
    try:
        from pdf2zh.toc_fix import fix_toc_pages
        from pdf2zh.ocr_pipeline import ScannedPdfTranslator as _SPT
        fb = _SPT(file_path="", output_dir="", pages=None, lang_out=lang_to,
                  translator=None, asset_dir=ASSET_DIR)._ocr_font_bytes()
        tr = translator_cls(lang_in=lang_from, lang_out=lang_to, model="", envs=envs)
        fixed = 0
        if file_mono.exists():
            fixed = fix_toc_pages(str(file_raw), str(file_mono), translator=tr, font_bytes=fb,
                                  dual=False, pages=pages,
                                  status_cb=lambda m: emit(93, m))
        if fixed:
            emit(94, f"目录页排版已还原（{fixed} 页）")
    except Exception as e:
        _log.warning("目录页排版还原跳过：%s", e)

    # ── 页码范围裁剪（pdf2zh 只翻选中页但输出整篇）──
    if pages:
        try:
            if os.path.exists(str(file_mono)):
                crop_to_pages(str(file_mono), pages, "mono")
        except Exception as e:
            _log.warning("页码裁剪跳过: %s", e)

    # ── 只保留单语版，删掉 pdf2zh 顺带产出的双语版 ──
    if file_dual.exists():
        try:
            os.remove(file_dual)
        except OSError:
            pass

    if net_state.aborted:
        raise RuntimeError(net_state.abort_reason or "翻译服务返回永久性错误")
    if net_state.mostly_failed:
        raise RuntimeError(net_state.network_failure_message)

    _log.info("翻译完成：%s，耗时 %.1fs，失败段=%d，告警=%d",
              os.path.basename(str(file_mono)), time.monotonic() - started_at,
              net_state.failed_count, len(net_state.warnings))
    if net_state.failed_count:
        emit(100, f"翻译完成（{net_state.failed_count} 段失败已保留原文）")
    else:
        emit(100, "翻译完成")
    return {"mono": str(file_mono)}

def _raise_for_net(worker, e):
    """把异常翻译成用户能看懂的错误信息（完整堆栈只写日志，不塞进弹窗）。"""
    ns = getattr(worker, "_net_state", None)
    if isinstance(e, (asyncio.CancelledError, KeyboardInterrupt)):
        return ns.abort_reason if (ns is not None and getattr(ns, "aborted", False)) else "已取消"
    if isinstance(e, LayoutModelError):
        return str(e)
    try:
        from pdf2zh.output_util import SourcePdfError
        if isinstance(e, SourcePdfError):
            return str(e)
    except Exception:
        pass
    if ns is not None and getattr(ns, "aborted", False):
        return ns.abort_reason
    if isinstance(e, RuntimeError) and not os.environ.get("PDF2ZH_DEBUG_TRACEBACK"):
        return str(e)
    return f"{type(e).__name__}: {e}"


class TranslateWorker(QThread):
    """单文件翻译线程。"""

    progress = pyqtSignal(int, str)     # 百分比, 描述
    finished = pyqtSignal(dict)         # {"mono": 输出路径}
    canceled = pyqtSignal()             # 用户主动取消（不是错误）
    error = pyqtSignal(str)

    def __init__(self, params: dict, parent=None):
        super().__init__(parent)
        self.setStackSize(WORKER_STACK_SIZE)
        self.params = params
        self.cancelled = False
        self._cancel_event = threading.Event()
        self._net_state = None

    def cancel(self):
        self._cancel_event.set()
        self.cancelled = True

    def _is_cancelled(self) -> bool:
        return self._cancel_event.is_set() or self.cancelled

    def _set_net_state(self, state):
        self._net_state = state

    def run(self):
        try:
            out = translate_one(
                self.params, self.progress.emit, self._is_cancelled,
                net_state_cb=self._set_net_state,
            )
            self.finished.emit(out)
        except (asyncio.CancelledError, KeyboardInterrupt):
            self._handle_cancel()
        except SystemExit:
            msg = "模型加载进程异常退出"
            _log.error("翻译失败：%s\n%s", msg, traceback.format_exc())
            self.error.emit(msg)
        except BaseException as e:  # noqa: BLE001 - 线程里必须兜住所有异常
            if isinstance(e, asyncio.CancelledError):
                self._handle_cancel()
                return
            msg = _raise_for_net(self, e)
            _log.error("翻译失败：%s", msg, exc_info=True)
            self.error.emit(msg)

    def _handle_cancel(self):
        ns = self._net_state
        if ns is not None and getattr(ns, "aborted", False):
            reason = ns.abort_reason or "翻译服务返回永久性错误"
            _log.error("翻译因永久性错误中止：%s", reason)
            self.error.emit(reason)
        else:
            _log.info("用户取消翻译")
            self.canceled.emit()

