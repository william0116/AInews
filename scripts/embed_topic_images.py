#!/Users/william/newscraft/.venv/bin/python
"""embed_topic_images.py — 从话题源 URL 抓取 OG 图片，嵌入文章正文

用法:
    python3 scripts/embed_topic_images.py \
        --topics data/02_parsed_topics.json \
        --article outputs/04_article_draft.md \
        --image-dir outputs/images \
        --output outputs/images/topic_images.json

功能:
    1. 遍历 topics 的 source_urls，抓取 OG image
    2. 下载图片到 image-dir/topic_N.png
    3. 在 article 中每个话题标题前插入 <!-- img:topic_N.png -->
    4. 输出 filename→本地路径 映射 JSON（供 wechat_upload_image.py 使用）
"""

import argparse
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path


# ── OG 图片抓取（复用 digest_cover.py 逻辑）──


def _extract_youtube_id(url: str) -> str | None:
    """从 YouTube URL 提取视频 ID"""
    patterns = [
        r'(?:youtube\.com/watch\?v=|youtu\.be/|youtube\.com/embed/)([a-zA-Z0-9_-]{11})',
    ]
    for pat in patterns:
        m = re.search(pat, url)
        if m:
            return m.group(1)
    return None


def _fetch_tweet_media(url: str, timeout: int = 12) -> str | None:
    """从 X/Twitter 推文 HTML 中提取内嵌媒体图（pbs.twimg.com/media/）

    推文自带的配图是内容相关的，而 og:image 通常是作者头像。
    返回第一个媒体图 URL，或 None。
    """
    try:
        result = subprocess.run(
            ["curl", "-sL", "--max-time", str(timeout),
             "-H", "User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
             url],
            capture_output=True, timeout=timeout + 5
        )
        if result.returncode != 0:
            return None
        html = result.stdout.decode("utf-8", errors="ignore")[:500000]
        # 提取所有 pbs.twimg.com/media/ URL（推文配图）
        media_urls = re.findall(
            r'https://pbs\.twimg\.com/media/([a-zA-Z0-9_-]+(?:\.\w+)?)', html
        )
        if media_urls:
            # 取第一个，确保有 :orig 后缀获取高清原图
            media_id = media_urls[0]
            if not media_id.endswith((".jpg", ".png", ".webp")):
                media_id += ".jpg"
            return f"https://pbs.twimg.com/media/{media_id}:orig"
        return None
    except Exception:
        return None


def _fetch_og_image(url: str, timeout: int = 10) -> str | None:
    """用 curl 抓取 og:image URL"""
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


def _download_image(url: str, dest: str, timeout: int = 15) -> bool:
    """用 curl 下载图片到 dest，成功返回 True"""
    try:
        result = subprocess.run(
            ["curl", "-sL", "--max-time", str(timeout),
             "-o", dest, url],
            capture_output=True, timeout=timeout + 5
        )
        if result.returncode == 0 and os.path.exists(dest):
            size = os.path.getsize(dest)
            return size > 2000  # 过滤掉小图标/占位图
        return False
    except Exception:
        return False


def fetch_topic_image(topic: dict, dest_path: str) -> bool:
    """抓取单个话题的 OG 图并保存到 dest_path

    优先级：YouTube 缩略图 > 非 X/Twitter 的 OG image
    X/Twitter 的 og:image 通常是作者头像，无内容相关性，直接跳过。
    成功返回 True
    """
    url = topic.get("url", "")
    if not url:
        return False

    # YouTube → 直接缩略图（高质量，内容相关）
    yt_id = _extract_youtube_id(url)
    if yt_id:
        for quality in ["maxresdefault", "hqdefault"]:
            thumb_url = f"https://img.youtube.com/vi/{yt_id}/{quality}.jpg"
            if _download_image(thumb_url, dest_path):
                return True

    # X/Twitter → 提取推文内嵌媒体图（非头像）
    tweet_media = _fetch_tweet_media(url)
    if tweet_media:
        return _download_image(tweet_media, dest_path)

    # 其他 URL → OG image（博客、新闻、GitHub 等通常有内容相关图）
    og_url = _fetch_og_image(url)
    if og_url:
        return _download_image(og_url, dest_path)

    return False


# ── 文章修改 ──


def embed_images_in_article(article_path: str, image_map: dict) -> str:
    """在文章中每个话题标题前插入 <!-- img:filename --> 注释

    Args:
        article_path: 文章 Markdown 文件路径
        image_map: {topic_index: filename} 映射（1-based index）

    Returns:
        修改后的文章内容
    """
    with open(article_path, "r", encoding="utf-8") as f:
        content = f.read()

    lines = content.split("\n")
    new_lines = []
    topic_counter = 0
    existing_imgs = set()

    # 先扫描已有图片注释
    for line in lines:
        m = re.match(r"^<!--\s*img:([^\s>]+)\s*-->$", line.strip())
        if m:
            existing_imgs.add(m.group(1))

    for line in lines:
        # 匹配话题标题行：①②③... 开头，包含 **
        topic_match = re.match(r"^([①②③④⑤⑥⑦⑧⑨⑩])\s*(.+)", line.strip())
        if topic_match and "**" in line:
            topic_counter += 1
            filename = image_map.get(topic_counter)
            # 防重复：如果该文件名的注释已存在，跳过
            if filename and filename not in existing_imgs:
                new_lines.append(f"<!-- img:{filename} -->")
        new_lines.append(line)

    return "\n".join(new_lines)


# ── 主流程 ──


def main():
    parser = argparse.ArgumentParser(
        description="从话题源 URL 抓取 OG 图片，嵌入文章正文"
    )
    parser.add_argument("--topics", required=True, help="02_parsed_topics.json 路径")
    parser.add_argument("--article", required=True, help="04_article_draft.md 路径")
    parser.add_argument("--image-dir", default="outputs/images", help="图片输出目录")
    parser.add_argument("--output", default="outputs/images/topic_images.json",
                        help="输出 filename→path 映射 JSON")
    parser.add_argument("--max-workers", type=int, default=4, help="并发抓取数")
    args = parser.parse_args()

    # 1. 加载话题
    with open(args.topics, "r", encoding="utf-8") as f:
        data = json.load(f)
    topics = data.get("topics", [])
    if not topics:
        print("⚠️  没有话题数据", file=sys.stderr)
        sys.exit(0)

    # 2. 确保输出目录存在
    image_dir = Path(args.image_dir)
    image_dir.mkdir(parents=True, exist_ok=True)

    # 3. 并发抓取 OG 图片
    print(f"🖼️  抓取 {len(topics)} 个话题的 OG 图片...", file=sys.stderr)
    image_map = {}  # topic_index (1-based) → filename

    def _fetch_one(idx: int, topic: dict):
        filename = f"topic_{idx}.png"
        dest = str(image_dir / filename)
        # 如果当天已下载则跳过（按日期缓存，避免复用昨天的旧图）
        if os.path.exists(dest) and os.path.getsize(dest) > 2000:
            mtime = datetime.fromtimestamp(os.path.getmtime(dest))
            if mtime.date() == datetime.now().date():
                return idx, filename, True
        ok = fetch_topic_image(topic, dest)
        return idx, filename, ok

    with ThreadPoolExecutor(max_workers=args.max_workers) as pool:
        futures = {
            pool.submit(_fetch_one, i, t): i
            for i, t in enumerate(topics, 1)
        }
        for future in as_completed(futures):
            idx, filename, ok = future.result()
            if ok:
                image_map[idx] = filename
                print(f"  ✅ 话题 {idx}: {filename}", file=sys.stderr)
            else:
                print(f"  ⚠️  话题 {idx}: 无图", file=sys.stderr)

    print(f"\n📊 成功抓取 {len(image_map)}/{len(topics)} 张图片", file=sys.stderr)

    # 4. 在文章中嵌入图片注释
    if not os.path.exists(args.article):
        print(f"⚠️  文章文件不存在: {args.article}", file=sys.stderr)
        sys.exit(1)

    modified = embed_images_in_article(args.article, image_map)
    with open(args.article, "w", encoding="utf-8") as f:
        f.write(modified)
    print(f"✅ 已在文章中嵌入 {len(image_map)} 张图片引用", file=sys.stderr)

    # 5. 输出 filename→本地路径 映射
    output_map = {}
    for idx, filename in image_map.items():
        output_map[filename] = str(image_dir / filename)

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(output_map, f, ensure_ascii=False, indent=2)
    print(f"✅ 映射已保存: {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
