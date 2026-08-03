#!/usr/bin/env python3
"""digest_cover.py — 每日AI速递封面图生成（话题原图混排版）

流程：
  1. 从 top 3 话题抓取 OG 图（curl）
  2. 处理：裁正方 → 缩放 → 高斯模糊 → 分类色调色
  3. 拼贴：主图 60% + 副图右侧上下
  4. 叠加半透明渐变遮罩
  5. 文字层：标题 + 头条 + 信息条

用法：
    python3 digest_cover.py \
        --topics data/02_parsed_topics.json \
        --output outputs/images/cover.png

依赖：Pillow（已内置）
"""

import argparse
import concurrent.futures
import hashlib
import io
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
except ImportError:
    print("❌ 缺少依赖: pip install Pillow", file=sys.stderr)
    sys.exit(1)


# ══════════════════════════════════════════════════════════════
# 常量
# ══════════════════════════════════════════════════════════════

COVER_SIZE = 1024

# 字体
FONT_PATHS = [
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
]
BOLD_FONT_PATHS = [
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
]

# 分类颜色
CATEGORY_THEMES = {
    "产品": {"tint": (0, 120, 255), "emoji": "🚀"},
    "模型": {"tint": (138, 43, 226), "emoji": "🧠"},
    "研究": {"tint": (34, 139, 34), "emoji": "🔬"},
    "行业": {"tint": (255, 140, 0), "emoji": "📊"},
    "开源": {"tint": (0, 0, 139), "emoji": "🔓"},
    "硬件": {"tint": (0, 191, 255), "emoji": "⚡"},
    "机器人": {"tint": (220, 20, 60), "emoji": "🤖"},
}
DEFAULT_TINT = (74, 144, 217)

CATEGORY_PRIORITY = ["产品", "模型", "研究", "行业", "开源", "硬件", "机器人"]


# ══════════════════════════════════════════════════════════════
# 工具函数
# ══════════════════════════════════════════════════════════════

def _find_font(paths: list, size: int) -> ImageFont.FreeTypeFont:
    for p in paths:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _classify_topic(topic: dict) -> str:
    """话题分类"""
    title = topic.get("title", "").lower()
    summary = topic.get("summary", "").lower()
    tags = " ".join(topic.get("tags", [])).lower()
    text = f"{title} {summary} {tags}"

    rules = {
        "产品": ["launch", "release", "update", "feature", "product", "tool", "beta", "发布", "上线", "更新", "功能"],
        "模型": ["model", "llm", "benchmark", "sota", "新模型", "开源模型", "模型发布"],
        "研究": ["arxiv", "paper", "research", "论文", "研究", "学术"],
        "行业": ["funding", "raises", "valuation", "market", "invest", "融资", "投资", "收购"],
        "开源": ["open source", "github", "apache", "开源", "代码库"],
        "硬件": ["chip", "gpu", "npu", "nvidia", "芯片", "算力", "硬件"],
        "机器人": ["robot", "embodied", "autonomous", "机器人", "无人驾驶", "具身"],
    }
    for cat in CATEGORY_PRIORITY:
        for kw in rules.get(cat, []):
            if kw in text:
                return cat
    return "行业"


def _truncate_cjk(text: str, max_chars: int) -> str:
    width = 0
    for i, ch in enumerate(text):
        ch_w = 2 if ord(ch) > 0x2E80 else 1
        if width + ch_w > max_chars:
            return text[:i] + "…"
        width += ch_w
    return text


# ══════════════════════════════════════════════════════════════
# OG 图抓取（curl）
# ══════════════════════════════════════════════════════════════

def _extract_youtube_id(url: str):
    patterns = [
        r"youtube\.com/watch\?v=([a-zA-Z0-9_-]{11})",
        r"youtu\.be/([a-zA-Z0-9_-]{11})",
        r"youtube\.com/embed/([a-zA-Z0-9_-]{11})",
    ]
    for p in patterns:
        m = re.search(p, url)
        if m:
            return m.group(1)
    return None


def _fetch_og_image(url: str, timeout: int = 10):
    """用 curl 抓取 og:image"""
    try:
        result = subprocess.run(
            ["curl", "-sL", "--max-time", str(timeout),
             "-H", "User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
             url],
            capture_output=True, timeout=timeout + 5
        )
        if result.returncode != 0:
            return None
        html = result.stdout.decode("utf-8", errors="ignore")[:300000]
        patterns = [
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']twitter:image["\']',
        ]
        for pat in patterns:
            m = re.search(pat, html, re.IGNORECASE)
            if m:
                img_url = m.group(1)
                if img_url.startswith("//"):
                    img_url = "https:" + img_url
                return img_url
        return None
    except Exception:
        return None


def _download_image_as_pil(url: str, timeout: int = 15):
    """用 curl 下载图片，返回 PIL Image"""
    try:
        result = subprocess.run(
            ["curl", "-sL", "--max-time", str(timeout), url],
            capture_output=True, timeout=timeout + 5
        )
        if result.returncode == 0 and len(result.stdout) > 1000:
            return Image.open(io.BytesIO(result.stdout))
        return None
    except Exception:
        return None


def _fetch_topic_og_image(topic: dict, timeout: int = 12):
    """抓取单个话题的 OG 图，返回 PIL Image 或 None"""
    url = topic.get("url", "")
    if not url:
        return None

    # YouTube → 直接缩略图
    yt_id = _extract_youtube_id(url)
    if yt_id:
        thumb_url = f"https://img.youtube.com/vi/{yt_id}/maxresdefault.jpg"
        img = _download_image_as_pil(thumb_url, timeout)
        if img and img.width >= 200:
            return img
        # fallback hqdefault
        thumb_url = f"https://img.youtube.com/vi/{yt_id}/hqdefault.jpg"
        img = _download_image_as_pil(thumb_url, timeout)
        if img and img.width >= 200:
            return img

    # 其他 URL → OG image
    og_url = _fetch_og_image(url, timeout)
    if og_url:
        img = _download_image_as_pil(og_url, timeout)
        if img and img.width >= 200:
            return img
    return None


def fetch_top_images(topics: list, max_count: int = 3) -> list:
    """并行抓取 top N 话题的 OG 图"""
    targets = topics[:max_count]
    images = [None] * len(targets)

    def _fetch_one(idx, topic):
        return idx, _fetch_topic_og_image(topic)

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_count) as pool:
        futures = [pool.submit(_fetch_one, i, t) for i, t in enumerate(targets)]
        for f in concurrent.futures.as_completed(futures, timeout=20):
            try:
                idx, img = f.result()
                images[idx] = img
            except Exception:
                pass

    return [img for img in images if img is not None]


# ══════════════════════════════════════════════════════════════
# 图片处理
# ══════════════════════════════════════════════════════════════

def _crop_to_square(img: Image.Image) -> Image.Image:
    """居中裁剪为正方形"""
    w, h = img.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    return img.crop((left, top, left + side, top + side))


def _apply_tint(img: Image.Image, tint_color: tuple, strength: float = 0.3) -> Image.Image:
    """给图片叠加色调"""
    # 创建纯色层
    tint_layer = Image.new("RGB", img.size, tint_color)
    # 混合
    return Image.blend(img, tint_layer, strength)


def _process_image(img: Image.Image, target_size: tuple, tint_color: tuple,
                    blur_radius: int = 8, brightness: float = 0.7) -> Image.Image:
    """处理单张图片：裁剪 → 缩放 → 模糊 → 调色 → 调亮度"""
    # 确保 RGB 模式（去除 alpha 通道）
    if img.mode != "RGB":
        img = img.convert("RGB")
    # 裁剪为正方形
    img = _crop_to_square(img)
    # 缩放
    img = img.resize(target_size, Image.LANCZOS)
    # 高斯模糊
    img = img.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    # 叠加色调
    img = _apply_tint(img, tint_color, strength=0.35)
    # 降低亮度（让文字更可读）
    enhancer = ImageEnhance.Brightness(img)
    img = enhancer.enhance(brightness)
    return img


# ══════════════════════════════════════════════════════════════
# 拼贴
# ══════════════════════════════════════════════════════════════

def _create_collage(images: list, tint_color: tuple) -> Image.Image:
    """将多张图片拼贴为 1024x1024 封面背景

    布局：
    - 1 张图：全屏
    - 2 张图：左 60% + 右 40%（上下分）
    - 3 张图：左 55% 大图 + 右侧上下各一小图
    """
    canvas = Image.new("RGB", (COVER_SIZE, COVER_SIZE), (30, 30, 50))

    if len(images) == 0:
        # 无图 → 纯色渐变
        draw = ImageDraw.Draw(canvas)
        for y in range(COVER_SIZE):
            ratio = y / COVER_SIZE
            r = int(30 + 20 * ratio)
            g = int(30 + 15 * ratio)
            b = int(50 + 30 * ratio)
            draw.line([(0, y), (COVER_SIZE, y)], fill=(r, g, b))
        return canvas

    if len(images) == 1:
        # 单图：全屏
        img = _process_image(images[0], (COVER_SIZE, COVER_SIZE), tint_color)
        return img

    if len(images) == 2:
        # 双图：左 60% + 右 40%
        left_w = int(COVER_SIZE * 0.6)
        right_w = COVER_SIZE - left_w
        top_h = COVER_SIZE // 2
        bottom_h = COVER_SIZE - top_h

        left_img = _process_image(images[0], (left_w, COVER_SIZE), tint_color, blur_radius=10)
        right_top = _process_image(images[1], (right_w, top_h), tint_color, blur_radius=8, brightness=0.65)
        right_bottom = _process_image(images[1], (right_w, bottom_h), tint_color, blur_radius=8, brightness=0.65)

        canvas.paste(left_img, (0, 0))
        canvas.paste(right_top, (left_w, 0))
        canvas.paste(right_bottom, (left_w, top_h))
        return canvas

    # 3 张图：左 55% 大图 + 右侧上下各一小图
    left_w = int(COVER_SIZE * 0.55)
    right_w = COVER_SIZE - left_w
    half_h = COVER_SIZE // 2

    big_img = _process_image(images[0], (left_w, COVER_SIZE), tint_color, blur_radius=10, brightness=0.55)
    small_top = _process_image(images[1], (right_w, half_h), tint_color, blur_radius=8, brightness=0.5)
    small_bottom = _process_image(images[2], (right_w, COVER_SIZE - half_h), tint_color, blur_radius=8, brightness=0.5)

    canvas.paste(big_img, (0, 0))
    canvas.paste(small_top, (left_w, 0))
    canvas.paste(small_bottom, (left_w, half_h))
    return canvas


# ══════════════════════════════════════════════════════════════
# 渐变遮罩
# ══════════════════════════════════════════════════════════════

def _add_overlay(canvas: Image.Image) -> Image.Image:
    """叠加半透明渐变遮罩，保证文字可读"""
    overlay = Image.new("RGBA", (COVER_SIZE, COVER_SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # 上半部分：深色渐变（从上到下，alpha 从 220 → 80）
    for y in range(COVER_SIZE // 2):
        ratio = y / (COVER_SIZE // 2)
        alpha = int(220 * (1 - ratio * 0.65))
        draw.line([(0, y), (COVER_SIZE, y)], fill=(20, 20, 40, alpha))

    # 下半部分：浅色渐变（alpha 从 80 → 160）
    for y in range(COVER_SIZE // 2, COVER_SIZE):
        ratio = (y - COVER_SIZE // 2) / (COVER_SIZE // 2)
        alpha = int(80 + 80 * ratio)
        draw.line([(0, y), (COVER_SIZE, y)], fill=(20, 20, 40, alpha))

    canvas_rgba = canvas.convert("RGBA")
    result = Image.alpha_composite(canvas_rgba, overlay)
    return result.convert("RGB")


# ══════════════════════════════════════════════════════════════
# 文字层
# ══════════════════════════════════════════════════════════════

def _render_text_layer(canvas: Image.Image, topics_data: dict, date_str: str,
                        tint_color: tuple) -> Image.Image:
    """在遮罩背景上叠加文字"""
    draw = ImageDraw.Draw(canvas, "RGBA")
    w, h = canvas.size

    # 字体
    font_en_small = _find_font(FONT_PATHS, 20)
    font_title = _find_font(BOLD_FONT_PATHS + FONT_PATHS, 52)
    font_headline = _find_font(BOLD_FONT_PATHS + FONT_PATHS, 24)
    font_date = _find_font(FONT_PATHS, 16)
    font_pill = _find_font(FONT_PATHS, 14)

    center_x = w // 2
    y_cursor = 80

    # 英文小标题
    en_text = "AI DAILY BRIEFING"
    en_bbox = draw.textbbox((0, 0), en_text, font=font_en_small)
    en_w = en_bbox[2] - en_bbox[0]
    draw.text(((w - en_w) // 2, y_cursor), en_text, fill=tint_color, font=font_en_small)
    y_cursor += 36

    # 中文大标题
    title_text = "每日AI速递"
    title_bbox = draw.textbbox((0, 0), title_text, font=font_title)
    title_w = title_bbox[2] - title_bbox[0]
    draw.text(((w - title_w) // 2, y_cursor), title_text, fill=(255, 255, 255), font=font_title)
    y_cursor += 72

    # 渐变分隔线
    line_w = int(w * 0.45)
    line_start_x = (w - line_w) // 2
    line_color_end = (255, 255, 255)
    for x in range(line_w):
        ratio = x / line_w
        r = int(tint_color[0] + (line_color_end[0] - tint_color[0]) * ratio)
        g = int(tint_color[1] + (line_color_end[1] - tint_color[1]) * ratio)
        b = int(tint_color[2] + (line_color_end[2] - tint_color[2]) * ratio)
        draw.line([(line_start_x + x, y_cursor), (line_start_x + x, y_cursor + 2)],
                   fill=(r, g, b, 255))
    y_cursor += 24

    # Top 3 头条
    topics = topics_data.get("topics", [])[:3]
    headline_colors = [
        (255, 255, 255),   # ① 白色最醒目
        (220, 220, 235),   # ② 浅灰
        (180, 180, 200),   # ③ 更浅
    ]
    num_symbols = ["①", "②", "③"]

    for i, topic in enumerate(topics):
        title = topic.get("title", "")
        display_title = _truncate_cjk(title, 26)
        color = headline_colors[i]
        num = num_symbols[i]
        full_line = f"{num} {display_title}"
        line_bbox = draw.textbbox((0, 0), full_line, font=font_headline)
        line_w = line_bbox[2] - line_bbox[0]
        x_pos = (w - line_w) // 2
        draw.text((x_pos, y_cursor), full_line, fill=color, font=font_headline)
        y_cursor += 38

    # 不足 3 条补空行
    for _ in range(3 - len(topics)):
        y_cursor += 38

    # 底部信息条
    bar_h = 60
    bar_y = h - bar_h
    # 底部背景加深
    draw.rectangle([(0, bar_y), (w, h)], fill=(20, 20, 40, 180))

    # 日期（左侧）
    draw.text((40, bar_y + 20), date_str, fill=(180, 180, 200), font=font_date)

    # 分类统计 pills（右侧）
    cat_counts = topics_data.get("cat_counts", {})
    pill_texts = []
    for cat in CATEGORY_PRIORITY:
        if cat in cat_counts:
            emoji = CATEGORY_THEMES.get(cat, {}).get("emoji", "•")
            pill_texts.append(f"{emoji}{cat_counts[cat]}")
    pill_str = "  ".join(pill_texts)
    pill_bbox = draw.textbbox((0, 0), pill_str, font=font_pill)
    pill_w = pill_bbox[2] - pill_bbox[0]
    draw.text((w - pill_w - 40, bar_y + 22), pill_str, fill=(180, 190, 220), font=font_pill)

    return canvas


# ══════════════════════════════════════════════════════════════
# 主流程
# ══════════════════════════════════════════════════════════════

def load_topics(topics_path: str) -> dict:
    with open(topics_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    topics = data.get("topics", [])
    if not topics:
        print("❌ 无话题数据", file=sys.stderr)
        sys.exit(1)

    # 排序
    topics.sort(key=lambda t: t.get("composite_score", t.get("heat_score", 0)), reverse=True)

    # 分类
    classified = {}
    for topic in topics:
        cat = _classify_topic(topic)
        classified.setdefault(cat, []).append(topic)

    cat_counts = {cat: len(items) for cat, items in classified.items()}
    dominant_cat = max(cat_counts, key=lambda c: cat_counts[c]) if cat_counts else "行业"

    return {
        "topics": topics,
        "cat_counts": cat_counts,
        "dominant_cat": dominant_cat,
        "total": len(topics),
    }


def main():
    parser = argparse.ArgumentParser(description="每日AI速递封面图生成（话题原图混排版）")
    parser.add_argument("--topics", required=True, help="02_parsed_topics.json 路径")
    parser.add_argument("--output", required=True, help="输出封面图路径")
    parser.add_argument("--date", default=None, help="日期（默认今天）")
    parser.add_argument("--no-og", action="store_true", help="跳过 OG 图抓取，用纯色背景")
    args = parser.parse_args()

    date_str = args.date or datetime.now().strftime("%Y-%m-%d")

    # 加载话题
    topics_data = load_topics(args.topics)
    dominant_cat = topics_data["dominant_cat"]
    tint_color = CATEGORY_THEMES.get(dominant_cat, {}).get("tint", DEFAULT_TINT)

    print(f"📰 加载 {topics_data['total']} 条话题", file=sys.stderr)
    cat_summary = " · ".join(
        f"{CATEGORY_THEMES.get(c, {}).get('emoji', '')}{c} {topics_data['cat_counts'][c]}"
        for c in CATEGORY_PRIORITY if c in topics_data["cat_counts"]
    )
    print(f"   分类: {cat_summary}", file=sys.stderr)
    print(f"   主分类: {dominant_cat} → 色调 {tint_color}", file=sys.stderr)

    # 抓取 OG 图
    images = []
    if not args.no_og:
        print(f"🔍 抓取 top {min(3, topics_data['total'])} 话题配图...", file=sys.stderr)
        images = fetch_top_images(topics_data["topics"], max_count=3)
        print(f"   成功抓取 {len(images)} 张", file=sys.stderr)
    else:
        print("ℹ️  跳过 OG 图抓取", file=sys.stderr)

    # 拼贴
    print("🎨 拼贴背景...", file=sys.stderr)
    canvas = _create_collage(images, tint_color)

    # 叠加遮罩
    print("🌫️  叠加渐变遮罩...", file=sys.stderr)
    canvas = _add_overlay(canvas)

    # 文字层
    print("✏️  渲染文字层...", file=sys.stderr)
    canvas = _render_text_layer(canvas, topics_data, date_str, tint_color)

    # 保存
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    canvas.save(args.output, "PNG", quality=95)
    file_size = Path(args.output).stat().st_size
    print(f"\n✅ 封面图已保存: {args.output} ({file_size} bytes)", file=sys.stderr)
    print(f"   尺寸: {canvas.size[0]}x{canvas.size[1]}", file=sys.stderr)


if __name__ == "__main__":
    main()
