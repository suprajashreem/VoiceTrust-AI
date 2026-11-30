# VoiceTrust AI – Understand Before You Agree.

Voice and multilingual helper for reading bank Terms & Conditions. Flask + SQLite backend, no-build web frontend, browser text-to-speech and speech-to-text.

## Run (one command, no keys needed)
    docker compose up --build
Open http://localhost:8000, register, then click **Try the sample agreement**.

## Optional: enable AI
    cp .env.example .env     # set GEMINI_API_KEY
    docker compose up --build
With a key: plain-language explanations, translation into 8 languages, and grounded Q&A. The UI asks for consent before a document is sent to Gemini.
Without a key the app runs in **rule-based mode**: keyword tags, figures and original clause text. It never presents rule output as AI.

## Run without Docker
    pip install -r requirements.txt && python -m flask --app app run

## API (session cookie auth)
POST /api/register, /api/login, /api/logout · GET /api/config
GET/POST /api/documents · POST /api/documents/sample · GET/DELETE /api/documents/<id>
POST /api/documents/<id>/chat · /translate · /review · GET/POST /api/documents/<id>/quiz

## Safeguards
Original clause always shown beside explanations. Answers cite clause refs or say "not found". Passwords hashed. Per-user ownership checks. 5 MB limit, type and signature checks. Document text is never logged. Delete removes all data. Review is not legal consent.

## Known limits
Voices for Indian languages depend on the device. Page refs are exact for PDFs only. Stored document text is not encrypted at rest.
