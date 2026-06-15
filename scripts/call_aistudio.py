import json, os, urllib.request, urllib.error

prompt_path = os.path.expanduser('~/newscraft/outputs/03_digest_prompt.md')
with open(prompt_path) as f:
    content = f.read()

payload = {
    'model': 'ernie-4.5-turbo-128k',
    'messages': [{'role': 'user', 'content': content}],
    'max_tokens': 3000
}

api_key = os.environ.get('AI_STUDIO_API_KEY', 'd98a632d65c681974e8')
url = 'https://aistudio.baidu.com/llm/lmapi/v3/chat/completions'

req = urllib.request.Request(
    url,
    data=json.dumps(payload).encode('utf-8'),
    headers={
        'Authorization': f'Bearer {api_key}',
        'Content-Type': 'application/json'
    },
    method='POST'
)

try:
    with urllib.request.urlopen(req, timeout=120) as resp:
        result = json.loads(resp.read().decode('utf-8'))
        print('SUCCESS')
        print('Choices:', len(result.get('choices', [])))
        if result.get('choices'):
            content = result['choices'][0]['message']['content']
            print('Content length:', len(content))
            out_path = os.path.expanduser('~/newscraft/outputs/04_article_draft.md')
            with open(out_path, 'w', encoding='utf-8') as f:
                f.write(content)
            print('Saved to:', out_path)
        print('Full response:', json.dumps(result)[:500])
except urllib.error.HTTPError as e:
    body = e.read().decode('utf-8')
    print('HTTP ERROR:', e.code, body[:500])
except Exception as e:
    print('ERROR:', e)