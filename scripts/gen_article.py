import subprocess, json

with open('/Users/william/newscraft/outputs/03_digest_prompt.md') as f:
    content = f.read()

payload = {
    'model': 'ernie-4.5-turbo-128k',
    'messages': [{'role': 'user', 'content': content}],
    'max_tokens': 3000
}

result = subprocess.run(
    ['curl', '-s', '-X', 'POST', 'https://aistudio.baidu.com/llm/lmapi/v3/chat/completions',
     '-H', 'Authorization: Bearer d98a632d65c681961bbe90a761da70a5243b74e8',
     '-H', 'Content-Type: application/json',
     '-d', json.dumps(payload)],
    capture_output=True, text=True
)

data = json.loads(result.stdout)
article = data['choices'][0]['message']['content']

# Fix duplicate word in title if present
lines = article.split('\n')
if lines and lines[0].startswith('# '):
    title = lines[0][2:]
    # Remove repeated patterns like "Google AI search is so broken Google AI search..."
    words = title.split()
    for i in range(len(words) - 3):
        pattern = ' '.join(words[i:i+4])
        rest = ' '.join(words[i+4:])
        if rest.startswith(pattern):
            fixed_title = ' '.join(words[:i+4])
            lines[0] = '# ' + fixed_title
            article = '\n'.join(lines)
            break

with open('/Users/william/newscraft/outputs/04_article_draft.md', 'w') as f:
    f.write(article)
print("Article saved")
print(lines[0])