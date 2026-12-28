import os
from dotenv import load_dotenv
load_dotenv()
print("GEMINI_API_KEY set:", bool(os.getenv("GEMINI_API_KEY")))
print("GROQ_API_KEY set:", bool(os.getenv("GROQ_API_KEY")))
print("GEMINI_MODEL in .env:", os.getenv("GEMINI_MODEL") or "(empty)")
print("GROQ_MODEL in .env:", os.getenv("GROQ_MODEL") or "(empty)")

g = os.getenv("GROQ_API_KEY")
if g:
    try:
        from groq import Groq
        print("\nGroq models:")
        for m in Groq(api_key=g).models.list().data:
            print("  ", m.id)
    except Exception as e:
        print("Groq list failed:", type(e).__name__, str(e)[:200])

k = os.getenv("GEMINI_API_KEY")
if k:
    try:
        from google import genai
        c = genai.Client(api_key=k)
        print("\nGemini models:")
        for m in c.models.list():
            print("  ", m.name)
    except Exception as e:
        print("Gemini list failed:", type(e).__name__, str(e)[:200])
