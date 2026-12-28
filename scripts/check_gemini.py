import os, pathlib, re
from dotenv import load_dotenv
for f in (".env", ".env.example"):
    p = pathlib.Path(f)
    if p.exists():
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            if line.strip().startswith(("GEMINI_API_KEY", "GOOGLE_API_KEY")):
                name, _, val = line.partition("=")
                print(f"{f}: {name.strip()} -> value filled: {bool(val.strip())}, length {len(val.strip())}")
load_dotenv()
k = os.getenv("GEMINI_API_KEY") or ""
print("loaded GEMINI_API_KEY:", bool(k), "| length:", len(k))
print("starts with AIza:", k.startswith("AIza"), "| has spaces or quotes:", bool(re.search(r"[\s\"']", k)))
print("GOOGLE_API_KEY also set (can override):", bool(os.getenv("GOOGLE_API_KEY")))
