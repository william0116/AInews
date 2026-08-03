#!/Users/william/newscraft/.venv/bin/python
"""fetch_topic_images.py — 从话题 URL 抓取配图并插入文章 Markdown

从 02_parsed_topics.json 读取每个话题的 url 字段，并行抓取 OG 图片，
下载到 outputs/images/topics/，在文章 Markdown 的每条新闻标题后插入
<!-- img:filename --> 占位注释。

用法:
    python3 fetch_topic_images.py \
        --topics data/02_parsed_topics.json \
        --article outputs/04_article_draft.md \
        --image-dir outputs/images/topics \
        [--max 10] [--timeout 15]

输出:
    - outputs/images/topics/ 目录下的图片文件
    - 修改后的 04_article_draft.md（插入图片注释）
    - outputs/images/topic_images.json（映射表）
"""

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import urllib.request
import urllib.error
from pathlib import Path

try:
    from PIL import Image
    import io
except ImportError:
    Image = None


# ── OG Image 抓取 ──

def _extract_youtube_id(url: str) -> str | None:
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


def _fetch_og_image(url: str, timeout: int = 10) -> str | None:
    """从 URL 抓取 og:image meta 标签（使用 curl，绕过代理问题）。"""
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
        # 尝试多种 OG image 匹配模式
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


def _download_image(url: str, timeout: int = 15) -> bytes | None:
    """下载图片返回 bytes（使用 curl）。"""
    try:
        result = subprocess.run(
            ["curl", "-sL", "--max-time", str(timeout), url],
            capture_output=True, timeout=timeout + 5
        )
        if result.returncode == 0 and len(result.stdout) > 1000:
            return result.stdout
        return None
    except Exception:
        return None


def _fetch_one_topic_image(topic: dict, timeout: int = 15) -> tuple[int, str | None, bytes | None]:
    """抓取单个话题的配图。返回 (rank, img_url, img_bytes)。"""
    rank = topic.get("rank", 0)
    url = topic.get("url", "")
    if not url:
        return (rank, None, None)

    # YouTube: 直接构造缩略图
    yt_id = _extract_youtube_id(url)
    if yt_id:
        thumb_url = f"https://img.youtube.com/vi/{yt_id}/maxresdefault.jpg"
        data = _download_image(thumb_url, timeout)
        if data and len(data) > 2000:
            return (rank, thumb_url, data)
        # fallback to hqdefault
        thumb_url = f"https://img.youtube.com/vi/{yt_id}/hqdefault.jpg"
        data = _download_image(thumb_url, timeout)
        if data and len(data) > 2000:
            return (rank, thumb_url, data)
        return (rank, None, None)

    # 其他 URL: OG image
    og_url = _fetch_og_image(url, timeout=8)
    if not og_url:
        return (rank, None, None)

    # 尝试获取大图
    big_url = re.sub(r":(large|medium|small)$", "", og_url)
    data = _download_image(big_url, timeout)
    if data and len(data) > 2000:
        return (rank, big_url, data)
    return (rank, None, None)


def fetch_all_images(topics: list, max_workers: int = 5, timeout: int = 15) -> dict:
    """并行抓取所有话题的配图。

    返回 {rank: {"url": str, "filename": str, "width": int, "height": int}}
    """
    results = {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(_fetch_one_topic_image, t, timeout): t
            for t in topics if t.get("url")
        }
        for future in concurrent.futures.as_completed(futures, timeout=timeout + 5):
            try:
                rank, img_url, img_data = future.result()
                if img_url and img_data:
                    results[rank] = {"url": img_url, "data": img_data}
            except Exception:
                pass

    return results


def save_images(results: dict, image_dir: Path, min_size: int = 300) -> dict:
    """保存图片到目录，过滤小图。返回 {rank: {url, filename, width, height}}。"""
    image_dir.mkdir(parents=True, exist_ok=True)
    saved = {}

    for rank, info in sorted(results.items()):
        data = info["data"]
        url = info["url"]

        # 检查图片尺寸
        if Image:
            try:
                img = Image.open(io.BytesIO(data))
                w, h = img.size
                if w < min_size or h < min_size:
                    print(f"  ⏭️  #{rank}: 图片太小 ({w}x{h})，跳过", file=sys.stderr)
                    continue
            except Exception:
                w, h = 0, 0
        else:
            w, h = 0, 0

        # 保存文件（加 inline_ 前缀，让 wechat_upload_image.py 自动识别为正文图）
        ext = "jpg"
        filename = f"inline_topic_{rank:02d}.{ext}"
        filepath = image_dir / filename
        filepath.write_bytes(data)

        saved[rank] = {
            "url": url,
            "filename": filename,
            "width": w,
            "height": h,
        }
        print(f"  ✅ #{rank}: {filename} ({w}x{h}, {len(data)} bytes)", file=sys.stderr)

    return saved


def insert_images_in_article(article_path: str, image_map: dict, topics: list = None) -> str:
    """在文章 Markdown 的话题标题后插入图片占位注释。

    image_map: {rank: {"filename": str, "url": str}}
    topics: 02_parsed_topics.json 中的话题列表，用于按标题匹配
    返回修改后的内容。
    """
    with open(article_path, "r", encoding="utf-8") as f:
        content = f.read()

    lines = content.split("\n")
    new_lines = []

    # 构建标题到 rank 的映射（优先使用 URL 匹配）
    title_to_rank = {}
    url_to_rank = {}
    if topics:
        for t in topics:
            rank = t.get("rank")
            if rank and rank in image_map:
                title = t.get("title", "").strip()
                url = t.get("url", "").strip()
                if title:
                    title_to_rank[title] = rank
                if url:
                    url_to_rank[url] = rank

    # 圈号映射
    num_syms = {"①": 1, "②": 2, "③": 3, "④": 4, "⑤": 5,
                "⑥": 6, "⑦": 7, "⑧": 8, "⑨": 9, "⑩": 10}

    for line in lines:
        new_lines.append(line)

        # 检测话题标题行（①②③... 开头 + 加粗标题）
        stripped = line.strip()
        is_topic_title = False
        for sym in num_syms:
            if stripped.startswith(sym) and "**" in stripped:
                is_topic_title = True
                break

        if is_topic_title and topics:
            # 提取标题文本（去掉圈号和加粗标记）
            title_match = re.search(r'[①②③④⑤⑥⑦⑧⑨⑩]\s*[*]{2}([^*]+)[*]{2}', stripped)
            if not title_match:
                # 尝试另一种格式
                title_match = re.search(r'[*]{2}([^*]+)[*]{2}', stripped)

            if title_match:
                article_title = title_match.group(1).strip()

                # 尝试精确匹配
                matched_rank = None
                if article_title in title_to_rank:
                    matched_rank = title_to_rank[article_title]
                else:
                    # 模糊匹配：检查文章标题是否包含话题标题，或话题标题是否包含文章标题
                    for topic_title, rank in title_to_rank.items():
                        if (topic_title in article_title or
                            article_title in topic_title or
                            # 去掉常见后缀后匹配
                            topic_title.split('：')[0].split(':')[0].strip() in article_title):
                            matched_rank = rank
                            break

                    # 关键词匹配（处理中英文标题翻译的情况）
                    if not matched_rank:
                        # 英文关键词 -> 中文关键词 的映射
                        keyword_map = {
                            'anthropic': ['anthropic', 'claude'],
                            'gpu': ['gpu', 'compute', '计算'],
                            'agentforce': ['agentforce'],
                            'coding agents': ['编码代理', '代码代理'],
                            'skill': ['技能', 'skill'],
                            'sandbox': ['沙箱', 'sandbox', '隔离'],
                            'contain': ['contain', '隔离', '控制'],
                        }

                        article_lower = article_title.lower()
                        for topic_title, rank in title_to_rank.items():
                            topic_lower = topic_title.lower()
                            for en_keyword, zh_keywords in keyword_map.items():
                                if en_keyword in topic_lower:
                                    for zh_kw in zh_keywords:
                                        if zh_kw in article_lower:
                                            matched_rank = rank
                                            break
                                if matched_rank:
                                    break
                            if matched_rank:
                                break

                if matched_rank and matched_rank in image_map:
                    filename = image_map[matched_rank]["filename"]
                    new_lines.append(f"<!-- img:{filename} -->")
                    del image_map[matched_rank]

    return "\n".join(new_lines)


def main():
    parser = argparse.ArgumentParser(description="从话题 URL 抓取配图并插入文章")
    parser.add_argument("--topics", required=True, help="02_parsed_topics.json 路径")
    parser.add_argument("--article", required=True, help="文章 Markdown 路径（04_article_draft.md）")
    parser.add_argument("--image-dir", required=True, help="图片输出目录")
    parser.add_argument("--max", type=int, default=10, help="最多抓取几张图")
    parser.add_argument("--timeout", type=int, default=15, help="单张图超时秒数")
    parser.add_argument("--min-size", type=int, default=300, help="最小图片尺寸（像素）")
    parser.add_argument("--output-map", default=None, help="输出映射表 JSON 路径")
    args = parser.parse_args()

    # 加载话题
    with open(args.topics, "r", encoding="utf-8") as f:
        data = json.load(f)
    topics = data.get("topics", [])[:args.max]

    urls_count = sum(1 for t in topics if t.get("url"))
    print(f"📰 加载 {len(topics)} 条话题（{urls_count} 条有 URL）", file=sys.stderr)

    # 并行抓取
    print(f"🔍 并行抓取配图（最多 {args.timeout}s）...", file=sys.stderr)
    results = fetch_all_images(topics, max_workers=5, timeout=args.timeout)
    print(f"📥 抓到 {len(results)} 张图", file=sys.stderr)

    # 保存图片
    image_dir = Path(args.image_dir)
    saved = save_images(results, image_dir, min_size=args.min_size)
    print(f"💾 保存 {len(saved)} 张配图到 {image_dir}", file=sys.stderr)

    # 插入到文章
    if saved:
        article_map = {k: v for k, v in saved.items()}
        new_content = insert_images_in_article(args.article, article_map, topics)
        with open(args.article, "w", encoding="utf-8") as f:
            f.write(new_content)
        print(f"📝 已在文章中插入 {len(saved)} 个图片占位", file=sys.stderr)

    # 输出映射表
    output_map = {str(k): {**v, "data": None} for k, v in saved.items()}
    output_path = args.output_map or str(Path(args.article).parent / "topic_images.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output_map, f, ensure_ascii=False, indent=2)
    print(f"📋 映射表已保存: {output_path}", file=sys.stderr)

    # 汇总
    print(f"\n✅ 完成: {len(saved)}/{len(topics)} 条话题有配图", file=sys.stderr)


if __name__ == "__main__":
    main()
