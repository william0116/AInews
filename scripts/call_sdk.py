#!/usr/bin/env python3
"""call_sdk.py — 用上海交大 API 生成文章草稿（替代百度 AI Studio）

用法:
    python3 scripts/call_sdk.py [--model glm] [--max-tokens 3000]

输入: outputs/03_digest_prompt.md（Step 4 生成的提示词）
输出: outputs/04_article_draft.md（Step 5 生成的草稿）

环境变量:
    SJTU_API_KEY  — 上海交大 API Key（自动从环境继承）
    SJTU_BASE_URL — API Base URL（默认: https://models.sjtu.edu.cn/api/v1）
"""

import os
import sys
import json
import time
import re
import subprocess


def strip_think_blocks(text: str) -> str:
    """移除 reasoning 模型输出中的 <think>...</think> 思考过程块。

    minimax-m2.7、deepseek-reasoner 等 reasoning 模型会把思考过程
    以 <think> 标签混入 content 字段，必须过滤掉否则会污染文章正文。
    """
    cleaned = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)
    # 清理多余空行（think 块移除后可能留下连续空行）
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned)
    return cleaned.strip()

# ── 配置 ──────────────────────────────────────────────────────────────────────

DEFAULT_MODEL = "minimax-m2.7"  # 主模型（API 端点接受的模型名）
FALLBACK_MODELS = ["qwen", "deepseek-chat", "minimax"]  # 备选模型
BASE_URL = os.environ.get("SJTU_BASE_URL", "https://models.sjtu.edu.cn/api/v1")
MAX_TOKENS = 3000


def check_env():
    api_key = os.environ.get("SJTU_API_KEY", "")
    if not api_key:
        print("ERROR: SJTU_API_KEY not set")
        print("  请确保 ~/.hermes/config.yaml 中配置了 model.api_key")
        sys.exit(1)
    return api_key


def call_model(model: str, prompt: str, api_key: str, max_tokens: int = MAX_TOKENS) -> str:
    """调用 SJTU API 生成文章，带自动重试和模型切换逻辑。"""

    endpoint = f"{BASE_URL}/chat/completions"
    models_to_try = [model] + [m for m in FALLBACK_MODELS if m != model]

    for attempt_model in models_to_try:
        payload = json.dumps({
            "model": attempt_model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": 0.7,
        })

        cmd = [
            "curl", "-s", "-X", "POST", endpoint,
            "-H", f"Authorization: Bearer {api_key}",
            "-H", "Content-Type: application/json",
            "-d", payload,
            "--max-time", "120",
        ]

        print(f"[call_sdk] 调用 {attempt_model}...", file=sys.stderr)
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=150)

        if result.returncode != 0:
            print(f"  curl failed (rc={result.returncode}): {result.stderr[:200]}",
                  file=sys.stderr)
            continue

        try:
            resp = json.loads(result.stdout)
        except json.JSONDecodeError as e:
            print(f"  JSON parse failed: {e}", file=sys.stderr)
            continue

        if "error" in resp:
            err = resp["error"]
            msg = err.get("message", str(err))
            print(f"  API 错误: {msg[:120]}", file=sys.stderr)

            # 429 Rate Limit — 等 30 秒重试当前模型
            if "rate limit" in msg.lower() or "429" in msg:
                print(f"  ⏳ Rate Limit，等 30 秒后重试...", file=sys.stderr)
                time.sleep(30)
                result2 = subprocess.run(cmd, capture_output=True, text=True, timeout=150)
                if result2.returncode == 0:
                    try:
                        resp2 = json.loads(result2.stdout)
                        # 检查重试结果
                        if "error" in resp2:
                            err2 = resp2["error"]
                            msg2 = err2.get("message", str(err2))
                            print(f"  重试仍失败: {msg2[:80]}", file=sys.stderr)
                            # 如果还是限流或不可用，继续下一个模型
                            if "rate limit" in msg2.lower() or "429" in msg2 or "not found" in msg2.lower():
                                continue
                            sys.exit(1)
                        choices2 = resp2.get("choices", [])
                        if choices2:
                            content = choices2[0]["message"].get("content", "")
                            if content:
                                tokens2 = resp2.get("usage", {}).get("total_tokens", "?")
                                actual_model2 = resp2.get("model", attempt_model)
                                print(f"[call_sdk] ✅ 重试成功 ({tokens2} tokens, model={actual_model2})",
                                      file=sys.stderr)
                                return content
                        # 重试返回空内容，继续下一模型
                        print(f"  重试返回空内容，尝试备选模型...", file=sys.stderr)
                        continue
                    except json.JSONDecodeError:
                        continue
                else:
                    continue

            # 模型名不被接受，切到备选模型
            if ("invalid model" in msg.lower() or "not found" in msg.lower()
                    or "malformed" in msg.lower()):
                print(f"  模型 {attempt_model} 不可用，尝试备选...", file=sys.stderr)
                continue

            sys.exit(1)

        choices = resp.get("choices", [])
        if not choices:
            print(f"  响应无 choices，尝试备选模型...", file=sys.stderr)
            continue

        raw_message = choices[0]["message"]
        content = raw_message.get("content", "") or raw_message.get("reasoning_content", "")
        if not content:
            print(f"  响应内容为空，尝试备选模型...", file=sys.stderr)
            continue

        usage = resp.get("usage", {})
        tokens = usage.get("total_tokens", "?")
        actual_model = resp.get("model", attempt_model)
        print(f"[call_sdk] ✅ 生成完成 ({tokens} tokens, model={actual_model})",
              file=sys.stderr)
        return content

    # 所有模型都失败
    print("[call_sdk] ❌ 所有模型均失败", file=sys.stderr)
    sys.exit(1)


def fix_duplicate_title(article: str) -> str:
    """修复标题中的重复词问题（与原逻辑一致）。"""
    lines = article.split('\n')
    if lines and lines[0].startswith('# '):
        title = lines[0][2:]
        words = title.split()
        for i in range(len(words) - 3):
            pattern = ' '.join(words[i:i+4])
            rest = ' '.join(words[i+4:])
            if rest.startswith(pattern):
                fixed_title = ' '.join(words[:i+4])
                lines[0] = '# ' + fixed_title
                article = '\n'.join(lines)
                print(f"[call_sdk] 修复重复标题: {fixed_title}", file=sys.stderr)
                break
    return article


def deduplicate_sections(article: str) -> str:
    """去除重复的 H2 章节（LLM 退化时常见：总结/参考资料无限循环）。

    策略：
    1. 按 H2 (## ) 分割文章为若干段落
    2. 相同标题的段落只保留第一次出现
    3. 语义重复的段落也合并（如"延伸阅读"和"参考资料"内容相同时只保留前者）
    4. 截断到第一个重复出现的位置（避免尾部无限循环垃圾）
    """
    import re

    lines = article.split('\n')
    sections = []  # list of (heading, lines)
    current_heading = None
    current_lines = []

    for line in lines:
        if line.startswith('## '):
            # 保存上一个 section
            sections.append((current_heading, current_lines))
            current_heading = line.strip()
            current_lines = [line]
        else:
            current_lines.append(line)

    # 保存最后一个 section
    sections.append((current_heading, current_lines))

    # 语义重复组：同一组内只保留第一个
    SEMANTIC_GROUPS = [
        {"延伸阅读", "参考资料", "参考链接", "参考来源"},
        {"总结", "结语", "写在最后", "写在末尾"},
    ]

    # 黑名单：模板中没有的 H2 章节，LLM 画蛇添足，无条件移除
    # 每个话题已有 💡 深度解读，不需要独立的汇总章节
    BLACKLIST = {"深度解读", "深度分析", "综合分析", "行动建议"}

    def _norm(heading: str) -> str:
        """规范化 heading 用于比较（去掉 ## 前缀、emoji 和空格）。"""
        h = re.sub(r'^##\s*', '', heading)
        h = re.sub(r'[🚀🧠🔬📊🔓⚡🤖📚🎯✨💡🔥⭐️]', '', h)
        return h.strip()

    def _semantic_key(heading: str) -> str | None:
        """返回语义组标识，不属于任何组返回 None。"""
        norm = _norm(heading)
        for group in SEMANTIC_GROUPS:
            if norm in group:
                return frozenset(group)
        return None

    # 去重：相同 heading 只保留第一次出现；语义重复组也只保留第一个
    seen_headings = set()
    seen_semantic_groups = set()
    deduped = []
    truncated = False

    for heading, sec_lines in sections:
        if heading is None:
            # 文章开头（H1 之前的内容），直接保留
            deduped.extend(sec_lines)
            continue

        norm = _norm(heading)

        # 1. 黑名单 → 无条件移除（LLM 自己加的模板外章节）
        if norm in BLACKLIST:
            print(f"[call_sdk] 移除模板外章节: {heading}", file=sys.stderr)
            truncated = True
            continue

        # 2. 完全相同标题 → 去重
        if norm in seen_headings:
            print(f"[call_sdk] 去除重复章节: {heading}", file=sys.stderr)
            truncated = True
            continue

        # 3. 语义重复组（延伸阅读/参考资料 等）→ 同组只保留第一个
        sem_key = _semantic_key(heading)
        if sem_key and sem_key in seen_semantic_groups:
            print(f"[call_sdk] 去除语义重复章节: {heading}", file=sys.stderr)
            truncated = True
            continue

        seen_headings.add(norm)
        if sem_key:
            seen_semantic_groups.add(sem_key)
        deduped.extend(sec_lines)

    result = '\n'.join(deduped).rstrip()

    # 清理尾部多余的 --- 分隔线
    result = re.sub(r'\n---\s*$', '', result)
    result = result.rstrip() + '\n'

    if truncated:
        print(f"[call_sdk] ✅ 已去除重复章节，文章从 {len(article)} → {len(result)} chars",
              file=sys.stderr)

    return result


def main():
    import argparse
    parser = argparse.ArgumentParser(description="用 SJTU API 生成文章草稿")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--max-tokens", type=int, default=MAX_TOKENS)
    args = parser.parse_args()

    api_key = check_env()

    # 读取提示词
    prompt_path = os.path.expanduser("~/newscraft/outputs/03_digest_prompt.md")
    with open(prompt_path, "r", encoding="utf-8") as f:
        prompt = f.read()

    # 调用模型
    article = call_model(args.model, prompt, api_key, args.max_tokens)

    # 过滤 reasoning 模型的思考过程块（minimax-m2.7 等会把 <think> 混入 content）
    original_len = len(article)
    article = strip_think_blocks(article)
    if len(article) != original_len:
        print(f"[call_sdk] 🧹 已移除 think 块，文章从 {original_len} → {len(article)} chars",
              file=sys.stderr)

    # 修复标题
    article = fix_duplicate_title(article)

    # 去除重复章节（LLM 退化时常见：总结/参考资料无限循环）
    article = deduplicate_sections(article)

    lines = article.split('\n')

    # 保存草稿
    out_path = os.path.expanduser("~/newscraft/outputs/04_article_draft.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(article)

    print(f"[call_sdk] ✅ 草稿已保存: {out_path} ({len(article)} chars)")
    print(f"[call_sdk] 首行: {lines[0][:100]}")


if __name__ == "__main__":
    main()