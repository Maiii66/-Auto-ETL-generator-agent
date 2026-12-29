import os
from dotenv import load_dotenv

load_dotenv()
k = os.getenv("GEMINI_API_KEY") or ""
print("loaded GEMINI_API_KEY:", bool(k))
print("GOOGLE_API_KEY also set:", bool(os.getenv("GOOGLE_API_KEY")))
