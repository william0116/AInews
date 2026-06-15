#!/usr/bin/env python3
import json, subprocess, sys, os

api_key = "d98a632d65c681974e8"  # AI Studio API key

# Read prompt
with open("outputs/03_digest_prompt.md") as f:
    prompt = f.read()

payload = {
    "model": "ernie-4.5-turbo-128k",
    "messages": [{"role": "user", "content": prompt}],
    "max_tokens": 3000
}

# Call API
result = subprocess.run([
    "curl", "-s", "-X", "POST",
    "https://aistudio.baidu.com/llm/lmapi/v3/chat/completions",
    "-H", f"Authorization: Bearer {api_key}",
    "-H", "Content-Type: application/json",
    "-d", json.dumps(payload)
], capture_output=True, text=True)

try:
    resp = json.loads(result.stdout)
    if "choices" in resp:
        content = resp["choices"][0]["message"]["content"]
    else:
        content = f"ERROR: {json.dumps(resp)[:500]}"
except:
    content = f"ERROR parsing response: {result.stdout[:500]}"

with open("outputs/04_article_draft.md", "w") as f:
    f.write(content)

print(content[:300])
print("\n--- Article saved ---")