import os, requests
from dotenv import load_dotenv
load_dotenv()
key = os.getenv("GEMINI_API_KEY")
model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
print("Key found:", bool(key), "| length:", len(key or ""), "| model:", model)
if not key:
    raise SystemExit("No key. Put GEMINI_API_KEY=... in a file named .env in this folder, then save it.")
r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
    headers={"x-goog-api-key": key.strip()},
    json={"contents": [{"parts": [{"text": "Translate 'Interest is 12.5% per annum' into Telugu."}]}]}, timeout=60)
print("HTTP status:", r.status_code)
print(r.text[:600])
