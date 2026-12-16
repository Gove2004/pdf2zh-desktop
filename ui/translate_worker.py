# -*- coding: utf-8 -*-
"""翻译流水线 —— 全项目唯一一份。

界面层（ui/pages/translate_page.py）只负责收集参数，具体流程都在这里：

    源文件修复/复制 → 版面模型(worker 线程内按需加载) → 网络策略
    → 自动术语提取 → [OCR 扫描件管线 | 普通流水线(可分块)]
    → 目录页排版还原 → 并排版 → 页码范围裁剪 → 按输出模式清理多余格式

对外提供：
    TranslateWorker       单文件翻译线程
    BatchTranslateWorker  批量翻译线程（同线程顺序跑，模型只加载一次）
    get_translator_class  按类名取翻译器
    parse_page_range      解析 "1-5, 8" 这样的页码范围
    OUTPUT_MODES          可选输出格式
"""
import asyncio
import logging
import os
import shutil
import time
import traceback
from pathlib import Path

import fitz  # PyMuPDF
from PyQt5.QtCore import QThread, pyqtSignal

# 工作线程栈大小：翻译大文档时 PDF 解析递归较深，子线程默认栈（约 1MB）余量不足。
# 栈是虚拟地址预留，不实际占用物理内存。
WORKER_STACK_SIZE = 64 * 1024 * 1024

# 产出目录（相对启动器设置的当前目录，即安装目录）
OUTPUT_DIR = Path("pdf2zh_files")

OUTPUT_MODES = {
    "仅翻译版": "mono",
    "双语交替": "dual",
    "双语并排": "side_by_side",
    "全部格式": "all",
}

_APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSET_DIR = os.path.join(_APP_DIR, "assets")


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


def parse_page_range(text: str):
    """解析 "1-5, 8, 10-12" → 0 起始的页码列表。"""
    pages = []
    for part in (text or "").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start, end = part.split("-", 1)
            pages.extend(range(int(start.strip()) - 1, int(end.strip())))
        else:
            pages.append(int(part) - 1)
    return sorted({p for p in pages if p >= 0})


def _same_file(a: str, b: str) -> bool:
    try:
        return os.path.exists(b) and os.path.samefile(a, b)
    except Exception:
        return os.path.abspath(a).lower() == os.path.abspath(b).lower()


def _pick_output_base(output: Path, filename: str, file_path: str) -> str:
    """输出重名时改成 name(1)、name(2)…；判断时看本次会写的全部文件。"""
    if not (output / f"{filename}.pdf").exists() or _same_file(file_path, str(output / f"{filename}.pdf")):
        return filename
    suffixes = ("", "-mono", "-dual", "-side_by_side")
    n = 0
    while True:
        base = filename if n == 0 else f"{filename}({n})"
        if not any((output / f"{base}{s}.pdf").exists() for s in suffixes):
            return base
        n += 1


def _copy_source(src: str, dst: str) -> None:
    """复制原文到输出目录：只复制内容，不带只读等文件属性。"""
    shutil.copyfile(src, dst)


def create_side_by_side_pdf(original_path: str, translated_path: str, output_path: str) -> str:
    """左右并排：左边原文页，右边译文页。"""
    doc_o = fitz.open(original_path)
    doc_t = fitz.open(translated_path)
    doc_out = fitz.open()
    try:
        for i in range(min(len(doc_o), len(doc_t))):
            ro, rt = doc_o[i].rect, doc_t[i].rect
            w = ro.width + rt.width
            h = max(ro.height, rt.height)
            page = doc_out.new_page(width=w, height=h)
            page.show_pdf_page(fitz.Rect(0, 0, ro.width, h), doc_o, i)
            page.show_pdf_page(fitz.Rect(ro.width, 0, w, h), doc_t, i)
            page.draw_line(fitz.Point(ro.width, 0), fitz.Point(ro.width, h), color=(0.7, 0.7, 0.7), width=1)
        doc_out.save(output_path, deflate=True, garbage=3)
    finally:
        doc_o.close()
        doc_t.close()
        doc_out.close()
    return output_path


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


def _formats_for(output_mode: str) -> tuple:
    """输出模式 → (要不要单语, 要不要双语, 要不要并排)。"""
    if output_mode == "all":
        return ("mono", "dual", "side_by_side")
    if output_mode in ("mono", "dual", "side_by_side"):
        return (output_mode,)
    return ("dual",)


def translate_one(params: dict, emit, cancelled) -> dict:
    """翻译单个文件。返回 {"mono": path, "dual": path, "side_by_side": path}（空串表示未产出）。

    emit(percent, desc) 用于上报进度；cancelled() 返回是否已请求取消。
    """
    from pdf2zh import net_policy
    from pdf2zh.output_util import ensure_resaveable_pdf, crop_to_pages

    translator_cls = params["translator"]
    file_path = params["file_path"]
    lang_from = params["lang_from"]
    lang_to = params["lang_to"]
    envs = params.get("envs") or {}
    pages = params.get("pages")
    out_mode = params.get("output_mode", "dual")
    formats = _formats_for(out_mode)
    output = Path(params.get("output_dir") or OUTPUT_DIR)
    output.mkdir(parents=True, exist_ok=True)

    cancellation_event = asyncio.Event()
    if cancelled():
        cancellation_event.set()

    net_state = None
    try:
        net_state = net_policy.install(cancellation_event=cancellation_event,
                                       service=getattr(translator_cls, "name", ""))
    except Exception as e:
        logging.warning(f"[net_policy] 未启用: {e}")

    model = _load_model(emit)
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
    file_sbs = output / f"{base}-side_by_side.pdf"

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
            is_cancelled=cancelled, asset_dir=ASSET_DIR,
        ).translate()
        if cancelled():
            raise asyncio.CancelledError()
        sbs_p = ""
        if "side_by_side" in formats and os.path.exists(mono_p):
            sbs_p = str(file_sbs)
            create_side_by_side_pdf(str(file_raw), mono_p, sbs_p)
        emit(100, "翻译完成")
        return {
            "mono": mono_p if "mono" in formats or "side_by_side" in formats else "",
            "dual": dual_p if "dual" in formats else "",
            "side_by_side": sbs_p if "side_by_side" in formats else "",
        }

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
    }

    # 自动术语：翻译前通读全文抽样，抽出对照表与手工术语库合并（手工优先）
    if params.get("auto_glossary"):
        try:
            from pdf2zh import auto_glossary as _ag
            inst = translator_cls(lang_in=lang_from, lang_out=lang_to, model="", envs=envs)
            doc = fitz.open(str(file_raw))
            auto = _ag.extract(doc, inst, lang_from, lang_to,
                               status_cb=lambda m: emit(0, m))
            doc.close()
            if auto:
                base_param["glossary"] = _ag.merge(auto, params.get("glossary") or {})
        except Exception as e:
            logging.warning(f"自动术语提取跳过: {e}")

    # ── 翻译主体：分块（仅全部页面时）或一次性 ──
    chunk_enabled = params.get("chunk_enabled", False)
    chunk_size = max(1, int(params.get("chunk_size", 50)))
    chunk_delay = max(0, int(params.get("chunk_delay", 10)))
    if chunk_enabled and pages is None:
        doc = fitz.open(str(file_raw))
        total_pages = len(doc)
        doc.close()
        num_chunks = (total_pages + chunk_size - 1) // chunk_size
        for idx in range(num_chunks):
            if cancelled():
                raise asyncio.CancelledError()
            start = idx * chunk_size
            end = min(start + chunk_size, total_pages)
            emit(int(idx / num_chunks * 100), f"分块翻译 {idx + 1}/{num_chunks}（第 {start + 1}-{end} 页）")
            base_param["pages"] = list(range(start, end))
            translate(**base_param)
            if chunk_delay and idx < num_chunks - 1 and not cancelled():
                for sec in range(chunk_delay, 0, -1):
                    if cancelled():
                        break
                    emit(int((idx + 1) / num_chunks * 100), f"暂停 {sec} 秒，避免限流…")
                    time.sleep(1)
        if cancelled():
            raise asyncio.CancelledError()
        emit(95, "正在合成完整输出…")
        base_param["pages"] = None
        translate(**base_param)
    else:
        base_param["pages"] = pages
        translate(**base_param)

    if cancelled():
        raise asyncio.CancelledError()

    # 大面积段落失败（服务不通/Key 失效）→ 绝不能当成功交付
    if net_state is not None and net_state.mostly_failed:
        raise RuntimeError(net_state.network_failure_message)

    if not file_mono.exists() or not file_dual.exists():
        raise RuntimeError("翻译完成但未生成输出文件")

    # ── 目录页排版还原 ──
    try:
        from pdf2zh.toc_fix import fix_toc_pages
        from pdf2zh.ocr_pipeline import ScannedPdfTranslator as _SPT
        fb = _SPT(file_path="", output_dir="", pages=None, lang_out=lang_to,
                  translator=None, asset_dir=ASSET_DIR)._ocr_font_bytes()
        tr = translator_cls(lang_in=lang_from, lang_out=lang_to, model="", envs=envs)
        fixed = 0
        for p, is_dual in ((file_mono, False), (file_dual, True)):
            if p.exists():
                fixed += fix_toc_pages(str(file_raw), str(p), translator=tr, font_bytes=fb,
                                       dual=is_dual, pages=pages,
                                       status_cb=lambda m: emit(93, m))
        if fixed:
            emit(94, f"目录页排版已还原（{fixed} 页）")
    except Exception:
        pass

    # ── 并排版（只在所选格式需要时拼）──
    sbs_path = ""
    if "side_by_side" in formats:
        emit(96, "正在生成双语并排版…")
        try:
            create_side_by_side_pdf(str(file_raw), str(file_mono), str(file_sbs))
            sbs_path = str(file_sbs)
        except Exception as e:
            logging.warning(f"并排版生成失败: {e}")

    # ── 页码范围裁剪（pdf2zh 只翻选中页但输出整篇）──
    if pages:
        try:
            for p, kind in ((str(file_mono), "mono"), (str(file_dual), "dual"), (sbs_path, "side_by_side")):
                if p and os.path.exists(p):
                    crop_to_pages(p, pages, kind)
        except Exception as e:
            logging.warning(f"页码裁剪跳过: {e}")

    # ── 按输出模式删掉不要的格式 ──
    mono_out = str(file_mono) if "mono" in formats else ""
    dual_out = str(file_dual) if "dual" in formats else ""
    if "all" not in formats:
        for p, fmt in ((str(file_mono), "mono"), (str(file_dual), "dual")):
            if fmt not in formats and os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass

    if net_state is not None and getattr(net_state, "failed_count", 0):
        emit(100, f"翻译完成（{net_state.failed_count} 段失败已保留原文）")
    else:
        emit(100, "翻译完成")
    return {"mono": mono_out, "dual": dual_out, "side_by_side": sbs_path}


def _raise_for_net(worker, e):
    """把异常翻译成用户能看懂的错误信息。"""
    if isinstance(e, (asyncio.CancelledError, KeyboardInterrupt)):
        ns = getattr(worker, "_net_state", None)
        return ns.abort_reason if (ns is not None and getattr(ns, "aborted", False)) else "已取消"
    if isinstance(e, LayoutModelError):
        return str(e)
    try:
        from pdf2zh.output_util import SourcePdfError
        if isinstance(e, SourcePdfError):
            return str(e)
    except Exception:
        pass
    ns = getattr(worker, "_net_state", None)
    if ns is not None and getattr(ns, "aborted", False):
        return ns.abort_reason
    return f"{e}\n\n{traceback.format_exc()[-800:]}"


class TranslateWorker(QThread):
    """单文件翻译线程。"""

    progress = pyqtSignal(int, str)     # 百分比, 描述
    finished = pyqtSignal(dict)         # {"mono","dual","side_by_side"}
    error = pyqtSignal(str)

    def __init__(self, params: dict, parent=None):
        super().__init__(parent)
        self.setStackSize(WORKER_STACK_SIZE)
        self.params = params
        self.cancelled = False

    def cancel(self):
        self.cancelled = True

    def run(self):
        try:
            out = translate_one(self.params, self.progress.emit, lambda: self.cancelled)
            self.finished.emit(out)
        except BaseException as e:  # noqa: BLE001 - 线程里必须兜住所有异常
            if isinstance(e, SystemExit):
                e = RuntimeError("模型加载进程异常退出")
            self.error.emit(_raise_for_net(self, e))


class BatchTranslateWorker(QThread):
    """多文件顺序翻译线程。"""

    started_file = pyqtSignal(int, int, str)   # 序号(1起), 总数, 文件名
    progress = pyqtSignal(int, str)             # 当前文件百分比, 描述
    file_finished = pyqtSignal(str, dict)       # 文件名, 结果
    file_error = pyqtSignal(str, str)           # 文件名, 错误
    batch_finished = pyqtSignal(int, int)       # 成功数, 失败数

    def __init__(self, files: list, params: dict, parent=None):
        super().__init__(parent)
        self.setStackSize(WORKER_STACK_SIZE)
        self.files = list(files)
        self.params = dict(params)
        self.cancelled = False

    def cancel(self):
        self.cancelled = True

    def run(self):
        ok = fail = 0
        total = len(self.files)
        for i, path in enumerate(self.files, 1):
            if self.cancelled:
                fail += 1
                continue
            name = os.path.basename(path)
            self.started_file.emit(i, total, name)
            p = dict(self.params)
            p["file_path"] = path
            try:
                out = translate_one(p, self.progress.emit, lambda: self.cancelled)
                ok += 1
                self.file_finished.emit(name, out)
            except BaseException as e:  # noqa: BLE001
                fail += 1
                self.file_error.emit(name, _raise_for_net(self, e))
        self.batch_finished.emit(ok, fail)