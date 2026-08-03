#!/usr/bin/env python3
"""call_sjtu_api.py — 用上海交大 API（minimax / glm）替代百度 AI Studio 生成文章草稿

用法:
    python3 scripts/call_sjtu_api.py [--model minimax|glm|...] [--max-tokens 3000]

输入: outputs/03_digest_prompt.md（Step 4 生成的提示词）
输出: outputs/04_article_draft.md（Step 5 生成的草稿）

环境变量:
    SJTU_API_KEY       — 上海交大 API Key（自动从环境继承）
    SJTU_BASE_URL      — API Base URL（默认: https://models.sjtu.edu.cn/api/v1）

可用模型（来自 /v1/models）:
    minimax, minimax-m2.7, glm, glm-5.1, qwen, qwen3.5-27b,
    deepseek-reasoner, deepseek-chat, deepseek-v3.2, claw

⚠️  注意：API 有 TPM 限制（10万/分钟），建议用 glm 作为备用
"""

import sys
import json
import subprocess
import re
import os
from pathlib import Path

# ── 配置 ──────────────────────────────────────────────────────────────────────

DEFAULT_MODEL = "minimax"       # 主模型（可用: minimax, deepseek-reasoner, qwen, glm）
FALLBACK_MODEL = "glm"          # 备选模型
BASE_URL = os.environ.get("SJTU_BASE_URL", "https://models.sjtu.edu.cn/api/v1")
MAX_TOKENS = 3000


def check_env():
    # SJTU_API_KEY 已通过 ~/.hermes/config.yaml 配置并注入到当前环境
    api_key = os.environ.get("SJTU_API_KEY", "")
    if not api_key:
        print("ERROR: SJTU_API_KEY not set")
        print("  请确保 ~/.hermes/config.yaml 中配置了 model.api_key")
        sys.exit(1)
    return api_key


def strip_think_blocks(content: str) -> str:
    """移除模型输出中的 <think>...</think> 块（deepseek-reasoner 等模型会输出 reasoning）"""
    original_len = len(content)
    content = re.sub(r'<think>.*?</think>\s*', '', content, flags=re.DOTALL).strip()
    if len(content) < original_len:
        removed = original_len - len(content)
        print(f"[call_sjtu_api] 🧹 已移除 <think> 块（{removed} chars）", file=sys.stderr)
    return content


def call_model(model: str, prompt: str, api_key: str, max_tokens: int = MAX_TOKENS) -> str:
    """调用 SJTU API 生成文章。"""

    endpoint = f"{BASE_URL}/chat/completions"
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.7,
    })

    cmd = [
        "curl", "-s", "-X", "POST",
        endpoint,
        "-H", f"Authorization: Bearer {api_key}",
        "-H", "Content-Type: application/json",
        "-d", payload,
        "--max-time", "120",
    ]

    print(f"[call_sjtu_api] 调用 {model}...", file=sys.stderr)
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=150)

    if result.returncode != 0:
        print(f"ERROR: curl failed (rc={result.returncode}): {result.stderr[:500]}", file=sys.stderr)
        sys.exit(1)

    try:
        resp = json.loads(result.stdout)
    except json.JSONDecodeError as e:
        print(f"ERROR: JSON parse failed: {e}", file=sys.stderr)
        print(f"  RAW: {result.stdout[:500]}", file=sys.stderr)
        sys.exit(1)

    # 错误处理
    if "error" in resp:
        err = resp["error"]
        print(f"ERROR: API 返回错误 - {err.get('message', err)}", file=sys.stderr)
        sys.exit(1)

    if not resp.get("choices"):
        print(f"WARNING: 响应无内容 (choices 为空)，model={model}", file=sys.stderr)
        if model == DEFAULT_MODEL:
            print("  → 尝试 fallback 模型 glm-5...", file=sys.stderr)
            return call_model(FALLBACK_MODEL, prompt, api_key, max_tokens)
        else:
            print("ERROR: 两次调用均返回空内容", file=sys.stderr)
            sys.exit(1)

    content = resp["choices"][0]["message"]["content"]
    usage = resp.get("usage", {})
    tokens_used = usage.get("total_tokens", 0)

    # 过滤 <think> 标签中的思考过程
    content = strip_think_blocks(content)

    print(f"[call_sjtu_api] ✅ 生成完成 ({tokens_used} tokens, model={model})", file=sys.stderr)
    return content


def main():
    import argparse
    parser = argparse.ArgumentParser(description="用 SJTU API 生成文章草稿")
    parser.add_argument("--model", default=DEFAULT_MODEL,
                       choices=["minimax", "glm", "deepseek-reasoner", "qwen", "qwen3.5-27b"],
                       help="使用的模型（默认: minimax）")
    parser.add_argument("--max-tokens", type=int, default=MAX_TOKENS,
                       help=f"最大输出 token 数（默认: {MAX_TOKENS}）")
    parser.add_argument("--input", default="outputs/03_digest_prompt.md",
                       help="Step 4 提示词文件（默认: outputs/03_digest_prompt.md）")
    parser.add_argument("--output", default="outputs/04_article_draft.md",
                       help="Step 5 草稿输出（默认: outputs/04_article_draft.md）")
    args = parser.parse_args()

    api_key = check_env()

    # 读取提示词
    prompt_path = Path(args.input)
    if not prompt_path.exists():
        print(f"ERROR: 输入文件不存在: {prompt_path}")
        sys.exit(1)

    with open(prompt_path, "r", encoding="utf-8") as f:
        prompt = f.read()

    print(f"[call_sjtu_api] 读取提示词: {len(prompt)} chars", file=sys.stderr)

    # 调用模型
    draft = call_model(args.model, prompt, api_key, args.max_tokens)

    # 保存草稿
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(draft)

    print(f"[call_sjtu_api] ✅ 草稿已保存: {output_path} ({len(draft)} chars)", file=sys.stderr)
    print(f"\n{'='*60}")
    print(draft[:2000])
    print("...[truncated]..." if len(draft) > 2000 else "")


if __name__ == "__main__":
    main()
