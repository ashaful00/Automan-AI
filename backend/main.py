"""AutoMan AI backend — FastAPI + SQLite.

Real integrations only: AI calls go to the provider's official API with the
user's own key. If no provider is configured, endpoints return a clear error
instead of fake results.
"""
import json, os, sqlite3, subprocess, time
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import httpx

PROXY = os.getenv("HTTPS_PROXY") or os.getenv("https_proxy") or None

BASE = Path(__file__).resolve().parent.parent
DB = BASE / "automan.db"
MEDIA = BASE / "media"; MEDIA.mkdir(exist_ok=True)

def db():
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row; return c

def init():
    c = db()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS connectors(id INTEGER PRIMARY KEY, name TEXT, category TEXT, provider TEXT, endpoint TEXT, api_key TEXT, model TEXT, enabled INTEGER DEFAULT 1, created_at REAL);
    CREATE TABLE IF NOT EXISTS accounts(id INTEGER PRIMARY KEY, platform TEXT, name TEXT, external_id TEXT, status TEXT DEFAULT 'pending_oauth');
    CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, kind TEXT, status TEXT, payload TEXT, result TEXT, error TEXT, created_at REAL);
    CREATE TABLE IF NOT EXISTS schedules(id INTEGER PRIMARY KEY, account_id INTEGER, time_hhmm TEXT, timezone TEXT DEFAULT 'Asia/Kolkata', enabled INTEGER DEFAULT 1);
    CREATE TABLE IF NOT EXISTS content(id INTEGER PRIMARY KEY, kind TEXT, title TEXT, status TEXT, path TEXT, created_at REAL);
    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
    """)
    c.commit()
    # Seed free, keyless providers so the app works without any API key.
    if c.execute("SELECT COUNT(*) FROM connectors").fetchone()[0] == 0:
        c.execute("INSERT INTO connectors(name,category,provider,endpoint,api_key,model,enabled,created_at) VALUES('Pollinations (Free)','text','pollinations','https://text.pollinations.ai','','',1,?)", (time.time(),))
        c.execute("INSERT INTO connectors(name,category,provider,endpoint,api_key,model,enabled,created_at) VALUES('Ollama (Local)','text','ollama','http://localhost:11434','','llama3.1',0,?)", (time.time(),))
        c.commit()
    c.close()

init()
app = FastAPI(title="AutoMan AI")

class ConnectorIn(BaseModel):
    name: str; category: str; provider: str
    endpoint: str = ""; api_key: str = ""; model: str = ""

class GenerateIn(BaseModel):
    prompt: str; task: str = "script"

class JobIn(BaseModel):
    kind: str = "script"; topic: str; language: str = "American English"

class ScheduleIn(BaseModel):
    account_id: int; time_hhmm: str; timezone: str = "Asia/Kolkata"

class SlideshowIn(BaseModel):
    images: list[str]; seconds_each: float = 3.0; title: str = "automan-video"

def mask(k: str) -> str:
    return ("••••" + k[-4:]) if k and len(k) > 4 else ("set" if k else "")

@app.get("/health")
def health(): return {"ok": True, "app": "AutoMan AI", "time": time.time()}

@app.get("/api/stats")
def stats():
    c = db()
    q = lambda s: c.execute(s).fetchone()[0]
    out = {
        "connected_accounts": q("SELECT COUNT(*) FROM accounts WHERE status='connected'"),
        "connected_ai_tools": q("SELECT COUNT(*) FROM connectors WHERE enabled=1"),
        "videos_generated": q("SELECT COUNT(*) FROM content WHERE kind='video' AND status='ready'"),
        "images_generated": q("SELECT COUNT(*) FROM content WHERE kind='image' AND status='ready'"),
        "scheduled_posts": q("SELECT COUNT(*) FROM schedules WHERE enabled=1"),
        "published_posts": q("SELECT COUNT(*) FROM content WHERE status='published'"),
        "failed_uploads": q("SELECT COUNT(*) FROM jobs WHERE status='failed'"),
        "automation_enabled": (c.execute("SELECT value FROM settings WHERE key='automation'").fetchone() or ["off"])[0] == "on",
    }
    c.close(); return out

@app.post("/api/automation")
def set_automation(on: bool):
    c = db(); c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('automation',?)", ("on" if on else "off",)); c.commit(); c.close()
    return {"automation_enabled": on}

@app.get("/api/connectors")
def list_connectors():
    c = db(); rows = [dict(r) for r in c.execute("SELECT * FROM connectors ORDER BY id")]; c.close()
    for r in rows: r["api_key"] = mask(r["api_key"] or "")
    return rows

@app.post("/api/connectors")
def add_connector(x: ConnectorIn):
    c = db(); cur = c.execute("INSERT INTO connectors(name,category,provider,endpoint,api_key,model,created_at) VALUES(?,?,?,?,?,?,?)",
        (x.name, x.category, x.provider, x.endpoint, x.api_key, x.model, time.time())); c.commit(); cid = cur.lastrowid; c.close()
    return {"id": cid}

@app.delete("/api/connectors/{cid}")
def del_connector(cid: int):
    c = db(); c.execute("DELETE FROM connectors WHERE id=?", (cid,)); c.commit(); c.close(); return {"ok": True}

@app.post("/api/connectors/{cid}/test")
def test_connector(cid: int):
    c = db(); r = c.execute("SELECT * FROM connectors WHERE id=?", (cid,)).fetchone(); c.close()
    if not r: raise HTTPException(404, "connector not found")
    url = r["endpoint"] or {"openai": "https://api.openai.com/v1/models", "anthropic": "https://api.anthropic.com/v1/models",
        "gemini": "https://generativelanguage.googleapis.com/v1beta/models", "ollama": "http://localhost:11434/api/tags"}.get(r["provider"], "")
    if not url: raise HTTPException(400, "No endpoint configured for this connector")
    headers = {}
    if r["provider"] == "openai" and r["api_key"]: headers["Authorization"] = f"Bearer {r['api_key']}"
    if r["provider"] == "anthropic" and r["api_key"]: headers = {"x-api-key": r["api_key"], "anthropic-version": "2023-06-01"}
    try:
        resp = httpx.Client(proxy=PROXY).get(url, headers=headers, timeout=15)
        return {"ok": resp.status_code < 400, "status": resp.status_code, "url": url}
    except Exception as e:
        return {"ok": False, "error": str(e), "url": url}

def ai_generate(prompt: str) -> tuple[str, str]:
    """Try configured text providers in order. Returns (text, provider)."""
    c = db(); rows = [dict(r) for r in c.execute("SELECT * FROM connectors WHERE enabled=1 AND category='text' ORDER BY id")]; c.close()
    errors = []
    for r in rows:
        try:
            if r["provider"] == "openai" and r["api_key"]:
                resp = httpx.Client(proxy=PROXY).post("https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {r['api_key']}"},
                    json={"model": r["model"] or "gpt-4o-mini", "messages": [{"role": "user", "content": prompt}]}, timeout=60)
                resp.raise_for_status(); return resp.json()["choices"][0]["message"]["content"], "openai"
            if r["provider"] == "anthropic" and r["api_key"]:
                resp = httpx.Client(proxy=PROXY).post("https://api.anthropic.com/v1/messages",
                    headers={"x-api-key": r["api_key"], "anthropic-version": "2023-06-01"},
                    json={"model": r["model"] or "claude-3-5-sonnet-latest", "max_tokens": 1500, "messages": [{"role": "user", "content": prompt}]}, timeout=60)
                resp.raise_for_status(); return resp.json()["content"][0]["text"], "anthropic"
            if r["provider"] == "gemini" and r["api_key"]:
                m = r["model"] or "gemini-1.5-flash"
                resp = httpx.Client(proxy=PROXY).post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={r['api_key']}",
                    json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=60)
                resp.raise_for_status(); return resp.json()["candidates"][0]["content"]["parts"][0]["text"], "gemini"
            if r["provider"] == "ollama":
                base = r["endpoint"] or "http://localhost:11434"
                resp = httpx.Client(proxy=PROXY).post(f"{base}/api/generate", json={"model": r["model"] or "llama3.1", "prompt": prompt, "stream": False}, timeout=120)
                resp.raise_for_status(); return resp.json()["response"], "ollama"
            if r["provider"] == "pollinations":
                from urllib.parse import quote
                resp = httpx.Client(proxy=PROXY).get(f"https://text.pollinations.ai/{quote(prompt[:1500])}", timeout=90)
                resp.raise_for_status(); return resp.text.strip(), "pollinations (free)"
        except Exception as e:
            errors.append(f"{r['provider']}: {e}")
    raise HTTPException(400, "No working text AI provider configured. Add a connector with a valid API key (OpenAI/Anthropic/Gemini) or a running Ollama. Errors: " + "; ".join(errors))

@app.post("/api/ai/generate")
def generate(x: GenerateIn):
    text, provider = ai_generate(x.prompt)
    return {"text": text, "provider": provider}

@app.post("/api/jobs")
def create_job(x: JobIn):
    c = db(); cur = c.execute("INSERT INTO jobs(kind,status,payload,created_at) VALUES(?,?,?,?)", (x.kind, "running", x.model_dump_json(), time.time())); jid = cur.lastrowid; c.commit()
    try:
        prompt = f"Write a {x.kind} about: {x.topic}. Language: {x.language}. Include a hook, main points, and a call to action."
        text, provider = ai_generate(prompt)
        c.execute("UPDATE jobs SET status='done', result=? WHERE id=?", (json.dumps({"text": text, "provider": provider}), jid))
        c.execute("INSERT INTO content(kind,title,status,path,created_at) VALUES('script',?,'ready','',?)", (x.topic, time.time()))
        c.commit(); c.close(); return {"id": jid, "status": "done", "provider": provider}
    except HTTPException as e:
        c.execute("UPDATE jobs SET status='failed', error=? WHERE id=?", (str(e.detail), jid)); c.commit(); c.close()
        return {"id": jid, "status": "failed", "error": str(e.detail)}

@app.get("/api/jobs")
def jobs():
    c = db(); rows = [dict(r) for r in c.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 50")]; c.close(); return rows

@app.post("/api/schedules")
def add_schedule(x: ScheduleIn):
    c = db(); cur = c.execute("INSERT INTO schedules(account_id,time_hhmm,timezone) VALUES(?,?,?)", (x.account_id, x.time_hhmm, x.timezone)); c.commit(); sid = cur.lastrowid; c.close()
    return {"id": sid}

@app.get("/api/schedules")
def schedules():
    c = db(); rows = [dict(r) for r in c.execute("SELECT * FROM schedules ORDER BY id")]; c.close(); return rows

@app.post("/api/video/slideshow")
def slideshow(x: SlideshowIn):
    imgs = [p for p in x.images if Path(p).exists()]
    if not imgs: raise HTTPException(400, "No existing image files provided")
    lst = MEDIA / "concat.txt"
    lst.write_text("".join(f"file '{p}'\nduration {x.seconds_each}\n" for p in imgs) + f"file '{imgs[-1]}'\n")
    out = MEDIA / f"{x.title}.mp4"
    r = subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,format=yuv420p", "-r", "30", "-c:v", "libx264", "-preset", "veryfast", str(out)], capture_output=True, text=True)
    if r.returncode != 0: raise HTTPException(500, "FFmpeg failed: " + r.stderr[-500:])
    c = db(); c.execute("INSERT INTO content(kind,title,status,path,created_at) VALUES('video',?,'ready',?,?)", (x.title, str(out), time.time())); c.commit(); c.close()
    return {"ok": True, "path": str(out)}

class ImageIn(BaseModel):
    prompt: str; width: int = 1080; height: int = 1080

class VoiceIn(BaseModel):
    text: str; voice: str = "en-US-ChristopherNeural"

@app.post("/api/image/generate")
def image_generate(x: ImageIn):
    from urllib.parse import quote
    url = f"https://image.pollinations.ai/prompt/{quote(x.prompt[:800])}?width={x.width}&height={x.height}&seed={int(time.time()) % 100000}&nologo=true"
    try:
        resp = httpx.Client(proxy=PROXY).get(url, timeout=120); resp.raise_for_status()
    except Exception as e:
        raise HTTPException(502, f"Free image provider failed: {e}")
    out = MEDIA / f"image-{int(time.time())}.jpg"; out.write_bytes(resp.content)
    c = db(); c.execute("INSERT INTO content(kind,title,status,path,created_at) VALUES('image',?,'ready',?,?)", (x.prompt[:80], str(out), time.time())); c.commit(); c.close()
    return {"ok": True, "path": str(out), "provider": "pollinations (free)"}

@app.post("/api/voice/tts")
async def voice_tts(x: VoiceIn):
    out = MEDIA / f"voice-{int(time.time())}.mp3"
    try:
        import edge_tts
        await edge_tts.Communicate(x.text, x.voice).save(str(out))
        return {"ok": True, "path": str(out), "provider": "edge-tts (free)"}
    except Exception:
        pass
    try:
        from gtts import gTTS
        gTTS(x.text).save(str(out))
        return {"ok": True, "path": str(out), "provider": "gTTS (free)"}
    except Exception as e:
        raise HTTPException(502, f"Voice generation failed: {e}")

@app.get("/api/content")
def content():
    c = db(); rows = [dict(r) for r in c.execute("SELECT * FROM content ORDER BY id DESC LIMIT 100")]; c.close(); return rows

app.mount("/web", StaticFiles(directory=str(BASE / "web")), name="web")

@app.get("/")
def index(): return FileResponse(BASE / "web" / "index.html")
