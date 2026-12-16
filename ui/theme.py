# -*- coding: utf-8 -*-
"""界面主题：浅色 / 夜晚两套配色，统一生成调色板与 QSS。

字号与间距统一用逻辑像素（Qt 按屏幕 DPR 自动放大），
内边距、圆角都从字号推导。
"""
from __future__ import annotations

import builtins

from PyQt5.QtGui import QColor, QPalette
from PyQt5.QtWidgets import QApplication

LIGHT = {
    "window": "#fafbfc",
    "surface": "#ffffff",
    "border": "#e0e4ea",
    "control_border": "#d0d5dd",
    "text": "#333333",
    "text_strong": "#1d2129",
    "secondary": "#666666",
    "muted": "#999999",
    "accent": "#4169E1",
    "accent_strong": "#165DFF",
    "accent_hover": "#0E42D2",
    "hover": "#f0f4ff",
    "pressed": "#e0e8ff",
    "selection": "#e8eeff",
    "disabled_bg": "#f5f5f5",
    "disabled_text": "#aaaaaa",
    "track": "#e8ecf4",
    "scroll_handle": "#c9ced6",
    "scroll_handle_hover": "#aab1bb",
    "tooltip_bg": "#FFFDF0",
    "tooltip_border": "#D4C89A",
    "preview_bg": "#f5f5f5",
    "page_frame": "#ffffff",
    "ind_bg": "#ffffff",
    "ind_border": "#c2c8d2",
}

DARK = {
    "window": "#1b1c1f",
    "surface": "#232529",
    "border": "#33363c",
    "control_border": "#3d4148",
    "text": "#e3e5ea",
    "text_strong": "#f2f3f5",
    "secondary": "#a3a7ae",
    "muted": "#7d828a",
    "accent": "#7aa2ff",
    "accent_strong": "#4c8dff",
    "accent_hover": "#3f7ae8",
    "hover": "#2b2f36",
    "pressed": "#333841",
    "selection": "#2f3a52",
    "disabled_bg": "#26282c",
    "disabled_text": "#6b7078",
    "track": "#2a2d33",
    "scroll_handle": "#454a53",
    "scroll_handle_hover": "#5a606b",
    "tooltip_bg": "#2b2e34",
    "tooltip_border": "#454a52",
    "preview_bg": "#141518",
    "page_frame": "#ffffff",
    "ind_bg": "#34383f",
    "ind_border": "#5c626c",
}

_BASE_FONT = 10


def colors(dark: bool) -> dict:
    return DARK if dark else LIGHT


def scaled_font(base_font: int = _BASE_FONT) -> int:
    dpr_scale = getattr(builtins, "_pdf2zh_dpr_scale", 1.0)
    return max(8, round(base_font * dpr_scale))


def palette(dark: bool) -> QPalette:
    t = colors(dark)
    p = QPalette()
    p.setColor(QPalette.Window, QColor(t["window"]))
    p.setColor(QPalette.WindowText, QColor(t["text"]))
    p.setColor(QPalette.Base, QColor(t["surface"]))
    p.setColor(QPalette.AlternateBase, QColor(t["hover"]))
    p.setColor(QPalette.Text, QColor(t["text"]))
    p.setColor(QPalette.Button, QColor(t["surface"]))
    p.setColor(QPalette.ButtonText, QColor(t["text"]))
    p.setColor(QPalette.BrightText, QColor("#ffffff"))
    p.setColor(QPalette.Highlight, QColor(t["accent"]))
    p.setColor(QPalette.HighlightedText, QColor("#ffffff" if not dark else "#101215"))
    p.setColor(QPalette.ToolTipBase, QColor(t["tooltip_bg"]))
    p.setColor(QPalette.ToolTipText, QColor(t["text"]))
    p.setColor(QPalette.PlaceholderText, QColor(t["muted"]))
    p.setColor(QPalette.Link, QColor(t["accent"]))
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        p.setColor(QPalette.Disabled, role, QColor(t["disabled_text"]))
    return p


def stylesheet(base_font: int = _BASE_FONT, dark: bool = False) -> str:
    t = colors(dark)
    f = scaled_font(base_font)
    f1 = f + 1
    fs = max(8, f - 1)
    ft = f + 2
    pad_v = max(3, f // 3)
    pad_h = max(6, f // 2)
    r = max(3, f // 3)
    r2 = r + 2
    ind = f
    bw = max(1, f // 14)
    sp = max(4, f // 3)
    sb = max(9, f - 1)
    return f"""
            * {{ font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif; font-size: {f}px; color: {t['text']}; }}
            QMainWindow, QDialog {{ background: {t['window']}; }}
            QWidget#leftPanel, QWidget#rightPanel {{ background: transparent; }}
            QGroupBox {{ font-weight: bold; font-size: {f1}px; color: {t['text']};
                border: {bw}px solid {t['border']}; border-radius: {r2}px; margin-top: {sp+4}px; padding-top: {f}px; }}
            QGroupBox::title {{ subcontrol-origin: margin; left: {pad_h+4}px; padding: 0 {sp}px; color: {t['accent']}; }}
            QGroupBox::title:disabled {{ color: {t['secondary']}; }}
            QGroupBox[collapsed="true"] {{ border: none; padding: 0px; margin-top: {sp+2}px; }}
            QGroupBox[collapsed="true"]::title {{ color: {t['text']}; }}
            QPushButton {{ border: {bw}px solid {t['control_border']}; border-radius: {r}px; padding: {pad_v}px {pad_h}px;
                background: {t['surface']}; color: {t['text']}; }}
            QPushButton:hover {{ background: {t['hover']}; border-color: {t['accent']}; }}
            QPushButton:pressed {{ background: {t['pressed']}; }}
            QPushButton:checked {{ background: {t['selection']}; border-color: {t['accent']}; color: {t['accent']}; }}
            QPushButton:disabled {{ background: {t['disabled_bg']}; color: {t['disabled_text']}; border-color: {t['border']}; }}
            QComboBox {{ border: {bw}px solid {t['control_border']}; border-radius: {r}px; padding: {pad_v}px {pad_h}px;
                background: {t['surface']}; color: {t['text']}; }}
            QComboBox:hover {{ border-color: {t['accent']}; }}
            QComboBox::drop-down {{ border: none; width: {f+6}px; }}
            QComboBox QAbstractItemView {{ border: {bw}px solid {t['control_border']}; border-radius: {r}px;
                background: {t['surface']}; color: {t['text']}; outline: none;
                selection-background-color: {t['selection']}; selection-color: {t['text_strong']}; padding: 2px; }}
            QLineEdit {{ border: {bw}px solid {t['control_border']}; border-radius: {r}px; padding: {pad_v}px {pad_h}px;
                background: {t['surface']}; color: {t['text']}; }}
            QLineEdit:focus {{ border-color: {t['accent']}; }}
            QSpinBox {{ border: {bw}px solid {t['control_border']}; border-radius: {r}px; padding: {pad_v-1}px {sp}px;
                background: {t['surface']}; color: {t['text']}; }}
            QSpinBox:focus {{ border-color: {t['accent']}; }}
            QCheckBox {{ spacing: {sp}px; color: {t['text']}; }}
            QCheckBox::indicator:unchecked {{ width: {ind}px; height: {ind}px;
                border: {bw}px solid {t['ind_border']}; border-radius: 3px; background: {t['ind_bg']}; }}
            QCheckBox::indicator:unchecked:hover {{ border-color: {t['accent']}; }}
            QCheckBox::indicator:unchecked:disabled {{ background: {t['disabled_bg']}; border-color: {t['border']}; }}
            QGroupBox::indicator {{ width: {ind}px; height: {ind}px; }}
            QGroupBox::indicator:unchecked {{ border: {bw}px solid {t['ind_border']}; border-radius: 3px;
                background: {t['ind_bg']}; }}
            QGroupBox::indicator:unchecked:hover {{ border-color: {t['accent']}; }}
            QListWidget {{ border: {bw}px solid {t['border']}; border-radius: {r}px; background: {t['surface']}; color: {t['text']}; }}
            QListWidget::item {{ padding: {pad_v-1}px {sp}px; }}
            QListWidget::item:selected {{ background: {t['selection']}; color: {t['text_strong']}; }}
            QTextEdit {{ border: {bw}px solid {t['control_border']}; border-radius: {r}px;
                background: {t['surface']}; color: {t['text']}; }}
            QTextEdit:focus {{ border-color: {t['accent']}; }}
            QProgressBar {{ border: none; border-radius: {r}px; background: {t['track']}; }}
            QProgressBar::chunk {{ background: {t['accent']}; border-radius: {r}px; }}
            QProgressBar#mainProgress {{ background: {t['track']}; }}
            QProgressBar#mainProgress::chunk {{ background: {t['accent']}; }}
            QProgressBar#mainProgress[done="true"]::chunk {{ background: #36CFC9; }}
            QScrollArea {{ border: none; background: transparent; }}
            QScrollArea > QWidget > QWidget {{ background: transparent; }}
            QScrollBar:vertical {{ background: transparent; width: {sb}px; margin: 0; }}
            QScrollBar::handle:vertical {{ background: {t['scroll_handle']}; border-radius: {max(2, r // 2)}px; min-height: 26px; }}
            QScrollBar::handle:vertical:hover {{ background: {t['scroll_handle_hover']}; }}
            QScrollBar:horizontal {{ background: transparent; height: {sb}px; margin: 0; }}
            QScrollBar::handle:horizontal {{ background: {t['scroll_handle']}; border-radius: {max(2, r // 2)}px; min-width: 26px; }}
            QScrollBar::handle:horizontal:hover {{ background: {t['scroll_handle_hover']}; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
            QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
            QToolTip {{ background: {t['tooltip_bg']}; color: {t['text']}; border: {bw}px solid {t['tooltip_border']};
                border-radius: {r2+2}px; padding: {pad_h}px {pad_h+4}px;
                font-family: "Microsoft YaHei"; font-size: {ft}px; }}
            QPushButton#translateBtn {{ background: {t['accent_strong']}; color: white; font-size: {f}px; font-weight: bold;
                padding: {pad_v+1}px {pad_h}px; border-radius: {r}px; border: none; }}
            QPushButton#translateBtn:hover {{ background: {t['accent_hover']}; }}
            QPushButton#translateBtn:disabled {{ background: {t['disabled_bg']}; color: {t['disabled_text']}; }}
            QPushButton#primaryOut {{ background: {t['accent']}; color: white; font-weight: bold;
                border: none; border-radius: {r}px; padding: {pad_v+1}px {pad_h}px; }}
            QPushButton#primaryOut:hover {{ background: {t['accent_hover']}; }}
            QPushButton#primaryOut:disabled {{ background: {t['disabled_bg']}; color: {t['disabled_text']}; }}
            QLabel#SectionTitle {{ font-size: {f1}px; font-weight: bold; color: {t['text_strong']}; }}
            QLabel#Hint {{ color: {t['muted']}; font-size: {fs}px; }}
            QLabel#StatusLabel {{ color: {t['secondary']}; font-size: {fs}px; }}
            QPushButton#LinkBtn {{ border: none; background: transparent; color: {t['accent']}; padding: 1px 2px; text-align: left; }}
            QPushButton#LinkBtn:hover {{ color: {t['accent_hover']}; background: transparent; }}
            """


def apply(base_font: int = _BASE_FONT, dark: bool = False) -> None:
    app = QApplication.instance()
    if app is None:
        return
    app.setPalette(palette(dark))
    app.setStyleSheet(stylesheet(base_font, dark))