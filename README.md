# AutoMan AI

AI-powered social media automation platform (backend + web dashboard + Android source).

## Run backend (Windows / Linux / macOS)
```bash
python -m venv .venv
.venv/bin/pip install -r backend/requirements.txt   # Windows: .venv\Scripts\pip
.venv/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8765
```
Open http://localhost:8765

## What works now
- Dashboard stats from SQLite (accounts, connectors, content, jobs, schedules)
- Connector Hub: add/list/delete/test AI connectors (real HTTP test)
- AI Provider Router: OpenAI, Anthropic Claude, Google Gemini, Ollama — uses your own API keys; clear error when none configured (no fake results)
- Script jobs with success/failure tracking
- Schedules table (per-account times + timezone)
- FFmpeg slideshow video export (9:16) from real image files

## Needs your accounts/keys for full automation
- Social publishing needs official developer apps + OAuth approval per platform (Meta, Google/YouTube, TikTok, etc.)
- AI generation needs your API keys or a local Ollama/ComfyUI install
- Android APK build needs Android Studio / Android SDK (source in `android/`)

## Security notes
- API keys are stored in the local SQLite DB and masked in API responses. For production, move keys to a secrets manager/KMS and enable HTTPS + auth.
- Never share API keys in chat; enter them in the app only.
