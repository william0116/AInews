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
import subprocess

# ── 配置 ──────────────────────────────────────────────────────────────────────

DEFAULT_MODEL = "minimax-m2.7"  # 主模型（API 端点接受的模型名）
FALLBACK_MODEL = "glm"          # 备选模型（名称宽松，API 会路由到 glm-5.1）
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
    models_to_try = [model]
    if model == DEFAULT_MODEL:
        models_to_try.append(FALLBACK_MODEL)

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

    # 修复标题
    article = fix_duplicate_title(article)
    lines = article.split('\n')

    # 保存草稿
    out_path = os.path.expanduser("~/newscraft/outputs/04_article_draft.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(article)

    print(f"[call_sdk] ✅ 草稿已保存: {out_path} ({len(article)} chars)")
    print(f"[call_sdk] 首行: {lines[0][:100]}")


if __name__ == "__main__":
    main()