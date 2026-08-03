#!/usr/bin/env python3
"""table_to_image.py — 将 Markdown 表格转换为图片（Pillow 版）

零依赖（仅 Pillow），无需 matplotlib。

功能：
  1. 从 Markdown 文件中提取所有表格
  2. 用 Pillow 渲染为 PNG 图片
  3. 返回「原始表格文本 → 图片路径」的映射

用法：
    python3 table_to_image.py --draft 04_draft.md --output-dir 05_images/tables/
"""

import argparse
import hashlib
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# ── 配置 ──────────────────────────────────────────────

# macOS 中文字体
_FONT_CANDIDATES = [
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
]

# 颜色
COLORS = {
    "bg": "#FFFFFF",
    "header_bg": "#1a1a2e",
    "header_fg": "#FFFFFF",
    "row_even": "#f8f9fa",
    "row_odd": "#FFFFFF",
    "border": "#dee2e6",
    "text": "#333333",
}

PADDING_X = 16
PADDING_Y = 10
ROW_HEIGHT = 40
HEADER_HEIGHT = 44
FONT_SIZE = 15
HEADER_FONT_SIZE = 14
MAX_COL_WIDTH = 300
MIN_COL_WIDTH = 80


def _find_font() -> str:
    """找到可用的中文字体"""
    import os
    for path in _FONT_CANDIDATES:
        if os.path.exists(path):
            return path
    # fallback: DejaVu
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", FONT_SIZE)
        return "DejaVuSans.ttf"
    except:
        return None


def _get_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """获取指定大小的字体"""
    font_path = _find_font()
    if font_path and font_path.endswith((".ttf", ".ttc")):
        try:
            return ImageFont.truetype(font_path, size)
        except:
            pass
    return ImageFont.load_default()


def _parse_table(lines: list[str]) -> list[list[str]]:
    """解析 Markdown 表格为二维列表"""
    rows = []
    for line in lines:
        line = line.strip()
        if not line.startswith("|"):
            continue
        # 跳过分隔行 |---|---|
        if re.match(r"^\|[\s\-:]+\|$", line) or re.match(r"^\|(\s*-+\s*\|)+\s*$", line):
            continue
        cells = [c.strip() for c in line.split("|")]
        # split 在首尾会产生空字符串
        if cells and cells[0] == "":
            cells = cells[1:]
        if cells and cells[-1] == "":
            cells = cells[:-1]
        if cells:
            rows.append(cells)
    return rows


def _render_table_image(rows: list[list[str]], font: ImageFont.FreeTypeFont,
                        header_font: ImageFont.FreeTypeFont) -> Image.Image:
    """渲染表格为 PIL Image"""
    if not rows:
        return None

    num_cols = max(len(r) for r in rows)

    # 计算每列宽度
    dummy_img = Image.new("RGB", (1, 1))
    dummy_draw = ImageDraw.Draw(dummy_img)

    col_widths = [MIN_COL_WIDTH] * num_cols
    for row in rows:
        for i, cell in enumerate(row):
            if i >= num_cols:
                break
            bbox = dummy_draw.textbbox((0, 0), cell, font=font)
            w = bbox[2] - bbox[0] + PADDING_X * 2
            col_widths[i] = max(col_widths[i], min(w, MAX_COL_WIDTH))

    total_width = sum(col_widths) + 2  # +2 for border
    header = rows[0]
    data_rows = rows[1:]
    total_height = HEADER_HEIGHT + ROW_HEIGHT * len(data_rows) + 2

    # 创建图片
    img = Image.new("RGB", (total_width, total_height), COLORS["bg"])
    draw = ImageDraw.Draw(img)

    # 画顶部边框
    draw.line([(0, 0), (total_width, 0)], fill=COLORS["border"], width=1)

    # 画表头
    y = 1
    draw.rectangle([(0, y), (total_width, y + HEADER_HEIGHT)], fill=COLORS["header_bg"])
    x = 1
    for i in range(num_cols):
        cell = header[i] if i < len(header) else ""
        bbox = draw.textbbox((0, 0), cell, font=header_font)
        tw = bbox[2] - bbox[0]
        tx = x + (col_widths[i] - tw) // 2
        ty = y + (HEADER_HEIGHT - (bbox[3] - bbox[1])) // 2
        draw.text((tx, ty), cell, fill=COLORS["header_fg"], font=header_font)
        # 列分隔线
        x += col_widths[i]
        if i < num_cols - 1:
            draw.line([(x, y), (x, y + HEADER_HEIGHT)], fill=COLORS["border"], width=1)

    y += HEADER_HEIGHT
    draw.line([(0, y), (total_width, y)], fill=COLORS["border"], width=1)

    # 画数据行
    for row_idx, row in enumerate(data_rows):
        bg = COLORS["row_even"] if row_idx % 2 == 0 else COLORS["row_odd"]
        draw.rectangle([(0, y), (total_width, y + ROW_HEIGHT)], fill=bg)

        x = 1
        for i in range(num_cols):
            cell = row[i] if i < len(row) else ""
            bbox = draw.textbbox((0, 0), cell, font=font)
            tw = bbox[2] - bbox[0]
            tx = x + (col_widths[i] - tw) // 2
            ty = y + (ROW_HEIGHT - (bbox[3] - bbox[1])) // 2
            draw.text((tx, ty), cell, fill=COLORS["text"], font=font)
            x += col_widths[i]
            if i < num_cols - 1:
                draw.line([(x, y), (x, y + ROW_HEIGHT)], fill=COLORS["border"], width=1)

        y += ROW_HEIGHT
        draw.line([(0, y), (total_width, y)], fill=COLORS["border"], width=1)

    # 圆角边框
    draw.rectangle([(0, 0), (total_width - 1, total_height - 1)], outline=COLORS["border"], width=1)

    return img


def extract_tables(md_content: str) -> list[str]:
    """提取 Markdown 中的所有表格（连续的 | 开头行）"""
    tables = []
    current_table = []
    in_table = False

    for line in md_content.split("\n"):
        stripped = line.strip()
        if stripped.startswith("|") and "|" in stripped[1:]:
            in_table = True
            current_table.append(stripped)
        else:
            if in_table and current_table:
                tables.append("\n".join(current_table))
                current_table = []
            in_table = False

    if current_table:
        tables.append("\n".join(current_table))

    return tables


def process_draft(draft_path: str, output_dir: str) -> dict:
    """处理 Markdown 文件，将表格转为图片，返回 {原始表格: 图片路径}"""
    draft_path = Path(draft_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    md_content = draft_path.read_text(encoding="utf-8")
    tables = extract_tables(md_content)

    if not tables:
        print("  ℹ️  未检测到表格", file=sys.stderr)
        return {}

    print(f"  📊 检测到 {len(tables)} 个表格", file=sys.stderr)

    font = _get_font(FONT_SIZE)
    header_font = _get_font(HEADER_FONT_SIZE, bold=True)

    mapping = {}
    for idx, table_text in enumerate(tables):
        rows = _parse_table(table_text.split("\n"))
        if not rows:
            continue

        img = _render_table_image(rows, font, header_font)
        if img is None:
            continue

        # 用表格内容 hash 作为文件名
        h = hashlib.md5(table_text.encode()).hexdigest()[:10]
        filename = f"table_{idx+1:02d}_{h}.png"
        filepath = output_dir / filename
        img.save(filepath, "PNG")

        mapping[table_text] = str(filepath)
        print(f"  ✅ 表格 {idx+1}: {filepath.name} ({img.width}x{img.height})", file=sys.stderr)

    return mapping


def main():
    parser = argparse.ArgumentParser(description="Markdown 表格 → 图片")
    parser.add_argument("--draft", required=True, help="Markdown 文件路径")
    parser.add_argument("--output-dir", required=True, help="图片输出目录")
    args = parser.parse_args()

    mapping = process_draft(args.draft, args.output_dir)
    print(f"\n共生成 {len(mapping)} 张表格图片")


if __name__ == "__main__":
    main()
