#!/Users/william/newscraft/.venv/bin/python
"""follow_builders_fetch.py — 从 follow-builders 准备好的 digest JSON 转换为 newscraft 话题格式

将 prepare-digest.js 的输出（builders 内容）转换为 topic_parse.py 兼容的格式，
作为每日速递的数据源替代 multisource_fetch.py。

follow-builders 提供:
  - x: AI builders 的推文
  - podcasts: 播客片段（含摘要）
  - blogs: 博客文章

用法:
    python3 scripts/follow_builders_fetch.py --digest-json digest.json --output topics.json

依赖:
    - prepare-digest.js 已生成的 JSON 文件
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path


def extract_tweet_topics(x_data: list) -> list:
    """从 builders 推文中提取话题条目"""
    topics = []
    for builder in x_data:
        name = builder.get("name", "")
        bio = builder.get("bio", "")
        tweets = builder.get("tweets", [])
        
        for tweet in tweets:
            text = tweet.get("text", "")
            url = tweet.get("url", "")
            
            if not text:
                continue
            
            # 提取关键词/主题
            text_lower = text.lower()
            
            # 分类判断
            category = "行业"
            emoji = "📊"
            
            if any(kw in text_lower for kw in ["launch", "release", "update", "feature", "product", "tool", "announce", "beta", "preview"]):
                category = "产品"
                emoji = "🚀"
            elif any(kw in text_lower for kw in ["new model", "model release", "open source", "llm", "sota", "benchmark", "weights"]):
                category = "模型"
                emoji = "🧠"
            elif any(kw in text_lower for kw in ["arxiv", "paper", "research", "study", "university", "icml", "neurips"]):
                category = "研究"
                emoji = "🔬"
            elif any(kw in text_lower for kw in ["raises", "funding", "valuation", "billion", "startup", "acqui", "ipo", "partnership"]):
                category = "行业"
                emoji = "📊"
            
            # 构建话题条目
            topics.append({
                "title": text[:120] + ("..." if len(text) > 120 else ""),
                "summary": text[:300],
                "content": text,
                "url": url,
                "source_urls": [url] if url else [],
                "source": "x",
                "author": name,
                "bio": bio,
                "category": category,
                "emoji": emoji,
                "collected_at": datetime.now().isoformat(),
            })
    
    return topics


def extract_podcast_topics(podcasts_data: list) -> list:
    """从播客中提取话题条目"""
    topics = []
    for podcast in podcasts_data:
        name = podcast.get("name", "")
        title = podcast.get("title", "")
        url = podcast.get("url", "")
        summary = podcast.get("summary", "")
        transcript = podcast.get("transcript", "")
        
        # 使用摘要或转录文本前500字作为内容
        content = summary or (transcript[:500] + "..." if transcript else title)
        
        topics.append({
            "title": f"[播客] {title}",
            "content": content,
            "url": url,
            "source_urls": [url] if url else [],
            "source": "podcast",
            "author": name,
            "bio": "",
            "category": "研究",
            "emoji": "🎙️",
            "collected_at": datetime.now().isoformat(),
        })
    
    return topics


def extract_blog_topics(blogs_data: list) -> list:
    """从博客中提取话题条目"""
    topics = []
    for blog in blogs_data:
        title = blog.get("title", "")
        url = blog.get("url", "")
        author = blog.get("author", "")
        summary = blog.get("summary", "")
        content = blog.get("content", "")
        
        # 分类
        category = "行业"
        emoji = "📝"
        content_lower = (content or summary or title).lower()
        
        if any(kw in content_lower for kw in ["launch", "release", "feature", "product"]):
            category = "产品"
            emoji = "🚀"
        elif any(kw in content_lower for kw in ["model", "llm", "open source", "sota"]):
            category = "模型"
            emoji = "🧠"
        elif any(kw in content_lower for kw in ["research", "paper", "study", "arxiv"]):
            category = "研究"
            emoji = "🔬"
        
        text_content = summary or (content[:300] + "..." if content else title)
        
        topics.append({
            "title": title,
            "content": text_content,
            "url": url,
            "source_urls": [url] if url else [],
            "source": "blog",
            "author": author,
            "bio": "",
            "category": category,
            "emoji": emoji,
            "collected_at": datetime.now().isoformat(),
        })
    
    return topics


def main():
    parser = argparse.ArgumentParser(
        description="Convert follow-builders digest JSON to newscraft topics format"
    )
    parser.add_argument(
        "--digest-json",
        required=True,
        help="Path to prepare-digest.js output JSON"
    )
    parser.add_argument(
        "--output",
        default="topics.json",
        help="Output path (default: topics.json)"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Max topics per source (default: 20)"
    )
    args = parser.parse_args()

    # 加载 follow-builders JSON
    with open(args.digest_json, "r", encoding="utf-8") as f:
        data = json.load(f)

    all_topics = []

    # 提取各类型话题
    x_data = data.get("x", [])
    podcasts_data = data.get("podcasts", [])
    blogs_data = data.get("blogs", [])
    stats = data.get("stats", {})

    print(f"[follow_builders_fetch] 加载数据: "
          f"builders={stats.get('xBuilders', len(x_data))}, "
          f"podcasts={stats.get('podcastEpisodes', len(podcasts_data))}, "
          f"blogs={stats.get('blogPosts', len(blogs_data))}", 
          file=sys.stderr)

    # 按优先级添加：podcasts > blogs > tweets
    podcast_topics = extract_podcast_topics(podcasts_data[:args.limit])
    blog_topics = extract_blog_topics(blogs_data[:args.limit])
    tweet_topics = extract_tweet_topics(x_data[:args.limit])

    all_topics.extend(podcast_topics)
    all_topics.extend(blog_topics)
    all_topics.extend(tweet_topics)

    print(f"[follow_builders_fetch] 提取 {len(all_topics)} 条话题 "
          f"(播客:{len(podcast_topics)} 博客:{len(blog_topics)} 推文:{len(tweet_topics)})",
          file=sys.stderr)

    # 输出
    output = {
        "source": "follow-builders",
        "generated_at": datetime.now().isoformat(),
        "feed_generated_at": stats.get("feedGeneratedAt"),
        "stats": stats,
        "topics": all_topics
    }

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"[follow_builders_fetch] 已保存到 {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
