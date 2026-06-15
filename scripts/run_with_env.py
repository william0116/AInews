import os, subprocess, sys

# Load from ~/newscraft/.env
dotenv = {}
with open(os.path.expanduser("~/newscraft/.env")) as f:
    for line in f:
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            if "MP_APP" in k or "AI_STUDIO" in k:
                dotenv[k] = v

os.environ.setdefault("WECHAT_APP_ID", dotenv.get("MP_APP_ID", ""))
os.environ.setdefault("WECHAT_APP_SECRET", dotenv.get("MP_APP_SECRET", ""))
os.environ.setdefault("AI_STUDIO_API_KEY", dotenv.get("AI_STUDIO_API_KEY", ""))

# Run the rest as given args
cmd = sys.argv[1:]
result = subprocess.run(cmd, env={**os.environ, **dotenv})
sys.exit(result.returncode)