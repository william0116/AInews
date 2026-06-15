import sys, json, subprocess, os

api_key = os.environ.get("AI_STUDIO_API_KEY", "")
if not api_key:
    print("ERROR: AI_STUDIO_API_KEY not set")
    sys.exit(1)

# Read the prompt
with open("outputs/03_digest_prompt.md", "r") as f:
    content = f.read()

payload = json.dumps({
    "model": "ernie-4.5-turbo-128k",
    "messages": [{"role": "user", "content": content}],
    "max_tokens": 3000
})

result = subprocess.run(
    ["curl", "-s", "-X", "POST",
     "https://aistudio.baidu.com/llm/lmapi/v3/chat/completions",
     "-H", f"Authorization: Bearer {api_key}",
     "-H", "Content-Type: application/json",
     "-d", payload],
    capture_output=True, text=True, timeout=120
)

print("STDOUT:", result.stdout[:3000])
print("STDERR:", result.stderr[:500])
print("RC:", result.returncode)