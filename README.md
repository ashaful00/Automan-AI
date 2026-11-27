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
- Free keyless providers seeded automatically: Pollinations text/image, gTTS/edge-tts voice, Ollama local preset
- Automation pipeline: topic/script → caption + hashtags → images → voice → 9:16 video with audio → VFX thumbnail (local image fallback if the free image service is rate-limited, always labeled)
- Caption/hashtag generator and thumbnail studio endpoints
- Scheduler worker: when Master Automation is on, due schedules run the pipeline automatically
- Lifetime topic queue: add topics anytime (`/api/topics` or dashboard); schedules use queued topics first, then evergreen rotation, so a one-time setup keeps running daily without repeating topics
- Script jobs with success/failure tracking
- FFmpeg slideshow video export (9:16) from real image files

## Needs your accounts/keys for full automation
- Social publishing needs official developer apps + OAuth approval per platform (Meta, Google/YouTube, TikTok, etc.)
- AI generation needs your API keys or a local Ollama/ComfyUI install
- Android APK build needs Android Studio / Android SDK (source in `android/`)

## Security notes
- API keys are stored in the local SQLite DB and masked in API responses. For production, move keys to a secrets manager/KMS and enable HTTPS + auth.
- Never share API keys in chat; enter them in the app only.
