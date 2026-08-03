#!/usr/bin/env python3
"""web_search.py — 网络搜索（零依赖，纯 HTTP）

用 DuckDuckGo lite 版搜索，无需任何第三方包。

用法:
    python3 web_search.py --query "Claude Code 2026" [--max-results 5]
    python3 web_search.py --fetch-url "https://example.com"

输出: JSON 到 stdout
"""

import argparse
import json
import re
import sys
import urllib.request
import urllib.parse
import html as html_module


def search(query: str, max_results: int = 5) -> list[dict]:
    """使用 DuckDuckGo lite 搜索，返回结果列表。"""
    try:
        url = "https://lite.duckduckgo.com/lite/"
        data = urllib.parse.urlencode({"q": query}).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
            "Content-Type": "application/x-www-form-urlencoded",
        })
        with urllib.request.urlopen(req, timeout=15) as resp:
            page = resp.read().decode("utf-8", errors="replace")

        # 解析 lite 版结果: <a rel="nofollow" href="URL" class="result-link">TITLE</a>
        results = []
        links = re.findall(
            r'<a[^>]+rel="nofollow"[^>]+href="([^"]+)"[^>]*class="result-link"[^>]*>([^<]+)</a>',
            page,
        )
        # 提取描述: <td class="result-snippet">TEXT</td>
        snippets = re.findall(r'<td\s+class="result-snippet"[^>]*>(.*?)</td>', page, re.DOTALL)

        for i, (href, title) in enumerate(links[:max_results]):
            title = html_module.unescape(title).strip()
            desc = ""
            if i < len(snippets):
                desc = re.sub(r"<[^>]+>", "", snippets[i])
                desc = html_module.unescape(desc).strip()
            results.append({"title": title, "url": href, "description": desc})

        return results
    except Exception as e:
        print(f"[web_search] search error: {e}", file=sys.stderr)
        return []


def fetch(url: str, max_chars: int = 4000) -> dict:
    """抓取 URL 正文（简单提取，零依赖）。"""
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
        })
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="replace")

        # 提取 title
        title_match = re.search(r"<title[^>]*>([^<]+)</title>", raw, re.IGNORECASE)
        title = html_module.unescape(title_match.group(1)).strip() if title_match else ""

        # 移除 script/style，取 text
        text = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", "", raw, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text).strip()

        return {
            "url": url,
            "title": title,
            "text": text[:max_chars],
            "error": None,
        }
    except Exception as e:
        return {"url": url, "title": "", "text": "", "error": str(e)[:200]}


def main():
    parser = argparse.ArgumentParser(description="网络搜索 + URL 抓取（零依赖）")
    parser.add_argument("--query", help="搜索关键词")
    parser.add_argument("--max-results", type=int, default=5, help="最大结果数")
    parser.add_argument("--fetch-url", help="抓取单个 URL")
    args = parser.parse_args()

    if args.query:
        results = search(args.query, args.max_results)
        print(json.dumps({"results": results}, ensure_ascii=False, indent=2))
    elif args.fetch_url:
        result = fetch(args.fetch_url)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
