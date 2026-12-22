# -*- coding: utf-8 -*-
"""术语库文本解析与导入格式归一化（纯函数，便于单元测试）。"""
from __future__ import annotations


def parse_glossary_text(text: str) -> dict[str, str]:
    """解析每行一条的术语库：``原文=译文``；忽略空行、注释与不完整行。"""
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        src, _, dst = line.partition("=")
        src = src.strip()
        dst = dst.strip()
        if src and dst:
            out[src] = dst
    return out


def normalize_glossary_import(raw_text: str) -> str:
    """把导入的 CSV/TSV 术语文件归一化成每行 ``原文=译文``。"""
    lines: list[str] = []
    for raw in (raw_text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        for sep in ("\t", ","):
            if sep in line and "=" not in line:
                a, _, b = line.partition(sep)
                a, b = a.strip(), b.strip()
                if a and b:
                    line = f"{a}={b}"
                break
        lines.append(line)
    return "\n".join(lines)