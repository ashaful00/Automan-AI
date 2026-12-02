"""AutoMan AI backend — FastAPI + SQLite.

Real integrations only: AI calls go to the provider's official API with the
user's own key. If no provider is configured, endpoints return a clear error
instead of fake results.
"""
import hashlib, hmac, json, os, re, secrets, sqlite3, subprocess, threading, time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from fastapi import FastAPI, Header, HTTPException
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
    CREATE TABLE IF NOT EXISTS topics(id INTEGER PRIMARY KEY, topic TEXT, status TEXT DEFAULT 'pending', created_at REAL, used_at REAL);
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT, email TEXT UNIQUE, salt TEXT, password_hash TEXT, created_at REAL);
    CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY, user_id INTEGER, token_hash TEXT UNIQUE, created_at REAL);
    """)
    c.commit()
    # Lightweight migrations for scheduler execution.
    cols = [r[1] for r in c.execute("PRAGMA table_info(schedules)")]
    if "topic" not in cols: c.execute("ALTER TABLE schedules ADD COLUMN topic TEXT DEFAULT ''")
    if "last_run" not in cols: c.execute("ALTER TABLE schedules ADD COLUMN last_run TEXT DEFAULT ''")
    if "run_count" not in cols: c.execute("ALTER TABLE schedules ADD COLUMN run_count INTEGER DEFAULT 0")
    acols = [r[1] for r in c.execute("PRAGMA table_info(accounts)")]
    if "access_token" not in acols: c.execute("ALTER TABLE accounts ADD COLUMN access_token TEXT DEFAULT ''")
    if "refresh_token" not in acols: c.execute("ALTER TABLE accounts ADD COLUMN refresh_token TEXT DEFAULT ''")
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
    account_id: int; time_hhmm: str; timezone: str = "Asia/Kolkata"; topic: str = ""

class SlideshowIn(BaseModel):
    images: list[str]; seconds_each: float = 3.0; title: str = "automan-video"

def mask(k: str) -> str:
    return ("••••" + k[-4:]) if k and len(k) > 4 else ("set" if k else "")

class RegisterIn(BaseModel):
    name: str; email: str; password: str

class LoginIn(BaseModel):
    email: str; password: str

def password_hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120000).hex()

def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

def create_session(c, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    c.execute("INSERT INTO sessions(user_id,token_hash,created_at) VALUES(?,?,?)", (user_id, token_hash(token), time.time()))
    return token

def current_user(authorization: str = ""):
    if not authorization.startswith("Bearer "): raise HTTPException(401, "login required")
    c = db(); row = c.execute("SELECT u.id,u.name,u.email FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?", (token_hash(authorization[7:]),)).fetchone(); c.close()
    if not row: raise HTTPException(401, "invalid token")
    return dict(row)

@app.get("/health")
def health(): return {"ok": True, "app": "AutoMan AI", "time": time.time()}

@app.post("/api/auth/register")
def auth_register(x: RegisterIn):
    email = x.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]: raise HTTPException(400, "valid email required")
    if len(x.password) < 6: raise HTTPException(400, "password must be at least 6 characters")
    if not x.name.strip(): raise HTTPException(400, "name required")
    salt = secrets.token_hex(16)
    c = db()
    try:
        cur = c.execute("INSERT INTO users(name,email,salt,password_hash,created_at) VALUES(?,?,?,?,?)", (x.name.strip(), email, salt, password_hash(x.password, salt), time.time()))
        token = create_session(c, cur.lastrowid); c.commit()
    except sqlite3.IntegrityError:
        c.close(); raise HTTPException(409, "account already exists")
    c.close(); return {"token": token, "user": {"name": x.name.strip(), "email": email}}

@app.post("/api/auth/login")
def auth_login(x: LoginIn):
    email = x.email.strip().lower(); c = db()
    row = c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not row or not hmac.compare_digest(password_hash(x.password, row["salt"]), row["password_hash"]):
        c.close(); raise HTTPException(401, "invalid email or password")
    token = create_session(c, row["id"]); c.commit(); c.close()
    return {"token": token, "user": {"name": row["name"], "email": row["email"]}}

@app.get("/api/auth/me")
def auth_me(authorization: str = Header(default="")):
    return {"user": current_user(authorization)}

@app.post("/api/auth/logout")
def auth_logout(authorization: str = Header(default="")):
    if authorization.startswith("Bearer "):
        c = db(); c.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash(authorization[7:]),)); c.commit(); c.close()
    return {"ok": True}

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
    c = db(); cur = c.execute("INSERT INTO schedules(account_id,time_hhmm,timezone,topic) VALUES(?,?,?,?)", (x.account_id, x.time_hhmm, x.timezone, x.topic)); c.commit(); sid = cur.lastrowid; c.close()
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

class CaptionIn(BaseModel):
    topic: str; script: str = ""

class ThumbnailIn(BaseModel):
    image_path: str; title: str; subtitle: str = ""

class PipelineIn(BaseModel):
    topic: str; script: str = ""; image_prompt: str = ""; voice: str = "en-US-ChristopherNeural"

class TopicIn(BaseModel):
    topic: str

class AccountIn(BaseModel):
    platform: str; name: str; external_id: str = ""; access_token: str = ""

class PublishIn(BaseModel):
    account_id: int; path: str; caption: str = ""; title: str = ""

def save_content(kind: str, title: str, path: str = ""):
    c = db(); c.execute("INSERT INTO content(kind,title,status,path,created_at) VALUES(?,?,'ready',?,?)", (kind, title[:120], path, time.time())); c.commit(); c.close()

def local_script(topic: str) -> str:
    t = topic.strip().rstrip(".")
    return (f"Stop scrolling. This is {t}. Most people miss the one detail that changes everything. "
            f"Here is the simple breakdown: start with the problem, watch the turning point, and notice the result. "
            f"That is why {t} matters right now. Follow for the next breakdown.")

def caption_pack(topic: str, script: str = "") -> dict:
    words = [w for w in re.findall(r"[A-Za-z0-9]+", topic) if len(w) > 2]
    tags = []
    for w in words[:5]: tags.append("#" + w[:1].upper() + w[1:])
    for extra in ["#Shorts", "#Viral", "#AutoManAI"]:
        if extra not in tags: tags.append(extra)
    caption = f"{topic.strip().rstrip('.')} — full breakdown inside. Watch till the end."
    return {"caption": caption, "hashtags": tags[:8]}

def local_image_file(prompt: str, width: int = 720, height: int = 1280) -> Path:
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (width, height), (11, 16, 32)); d = ImageDraw.Draw(img, "RGBA")
    for y in range(height):
        d.line([(0, y), (width, y)], fill=(11 + int(50 * y / height), 16, 32 + int(90 * y / height)))
    d.ellipse([width * .55, height * .08, width * 1.25, height * .42], fill=(124, 58, 237, 90))
    d.ellipse([-width * .25, height * .55, width * .45, height * .9], fill=(37, 99, 235, 80))
    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    try: font = ImageFont.truetype(font_path, 54)
    except Exception: font = ImageFont.load_default()
    words = prompt.upper().split()[:10]; lines = []; cur = ""
    for w in words:
        if len(cur + " " + w) > 16 and cur: lines.append(cur); cur = w
        else: cur = (cur + " " + w).strip()
    if cur: lines.append(cur)
    y = height // 2 - len(lines) * 34
    for line in lines[:5]:
        d.text((width // 2, y), line, font=font, fill=(255, 255, 255), anchor="ma", stroke_width=3, stroke_fill=(0, 0, 0)); y += 68
    out = MEDIA / f"image-local-{int(time.time() * 1000)}.jpg"; img.save(out, quality=90); return out

def image_file(prompt: str, width: int = 720, height: int = 1280) -> tuple[Path, str]:
    from urllib.parse import quote
    for attempt in range(3):
        url = f"https://image.pollinations.ai/prompt/{quote(prompt[:800])}?width={width}&height={height}&seed={int(time.time() * 1000) % 1000000 + attempt}&nologo=true"
        try:
            resp = httpx.Client(proxy=PROXY).get(url, timeout=120); resp.raise_for_status()
            out = MEDIA / f"image-{int(time.time() * 1000)}.jpg"; out.write_bytes(resp.content); return out, "pollinations (free)"
        except Exception:
            time.sleep(3)
    return local_image_file(prompt, width, height), "local-fallback"

def voice_file(text: str) -> Path:
    from gtts import gTTS
    out = MEDIA / f"voice-{int(time.time() * 1000)}.mp3"; gTTS(text[:900]).save(str(out)); return out

def media_duration(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try: return float(r.stdout.strip())
    except Exception: return 12.0

def thumbnail_file(image_path: str, title: str, subtitle: str = "") -> Path:
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    img = ImageOps.fit(Image.open(image_path).convert("RGB"), (1280, 720))
    overlay = Image.new("RGBA", (1280, 720), (0, 0, 0, 0)); d = ImageDraw.Draw(overlay)
    for y in range(420, 720): d.line([(0, y), (1280, y)], fill=(0, 0, 0, int(180 * (y - 420) / 300)))
    img = Image.alpha_composite(img.convert("RGBA"), overlay); d = ImageDraw.Draw(img)
    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    try: font = ImageFont.truetype(font_path, 72); small = ImageFont.truetype(font_path, 34)
    except Exception: font = ImageFont.load_default(); small = font
    words = title.upper().split(); lines = []; cur = ""
    for w in words:
        if len(cur + " " + w) > 22 and cur: lines.append(cur); cur = w
        else: cur = (cur + " " + w).strip()
    if cur: lines.append(cur)
    y = 720 - 70 - len(lines[:3]) * 82
    for line in lines[:3]:
        d.text((42, y), line, font=font, fill=(255, 255, 255), stroke_width=5, stroke_fill=(0, 0, 0)); y += 82
    if subtitle: d.text((44, y + 4), subtitle.upper()[:60], font=small, fill=(255, 214, 64), stroke_width=3, stroke_fill=(0, 0, 0))
    out = MEDIA / f"thumbnail-{int(time.time() * 1000)}.png"; img.convert("RGB").save(out); return out

def run_pipeline(topic: str, script: str = "", image_prompt: str = "", voice: str = "en-US-ChristopherNeural") -> dict:
    c = db(); cur = c.execute("INSERT INTO jobs(kind,status,payload,created_at) VALUES('pipeline','running',?,?)", (json.dumps({"topic": topic}), time.time())); jid = cur.lastrowid; c.commit(); c.close()
    try:
        if script.strip(): text, provider = script.strip(), "user"
        else:
            try: text, provider = ai_generate(f"Write a 70-90 word vertical-video narration script about: {topic}. Hook first, simple American English, end with a follow call to action.")
            except HTTPException: text, provider = local_script(topic), "local-template"
        cap = caption_pack(topic, text)
        base_prompt = image_prompt.strip() or f"cinematic vertical photo about {topic}, realistic, dramatic natural light, detailed"
        image_results = [image_file(base_prompt + suffix) for suffix in ["", ", close-up detail", ", wide dramatic angle"]]
        images = [p for p, _ in image_results]; image_provider = ", ".join(sorted(set(p for _, p in image_results)))
        voice_path = voice_file(text)
        seconds_each = max(2.0, media_duration(voice_path) / len(images))
        lst = MEDIA / f"pipeline-{jid}.txt"; lst.write_text("".join(f"file '{p}'\nduration {seconds_each}\n" for p in images) + f"file '{images[-1]}'\n")
        silent = MEDIA / f"pipeline-{jid}-silent.mp4"; final = MEDIA / f"pipeline-{jid}.mp4"
        r = subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,format=yuv420p", "-r", "30", "-c:v", "libx264", "-preset", "veryfast", str(silent)], capture_output=True, text=True)
        if r.returncode != 0: raise RuntimeError("FFmpeg video failed: " + r.stderr[-400:])
        r = subprocess.run(["ffmpeg", "-y", "-i", str(silent), "-i", str(voice_path), "-c:v", "copy", "-c:a", "aac", "-shortest", str(final)], capture_output=True, text=True)
        if r.returncode != 0: raise RuntimeError("FFmpeg audio failed: " + r.stderr[-400:])
        thumb = thumbnail_file(str(images[0]), topic, "AutoMan AI")
        save_content("script", topic); save_content("caption", cap["caption"])
        for p in images: save_content("image", topic, str(p))
        save_content("video", topic, str(final)); save_content("thumbnail", topic, str(thumb))
        result = {"id": jid, "status": "done", "provider": provider, "image_provider": image_provider, "script": text, "caption": cap["caption"], "hashtags": cap["hashtags"], "images": [str(p) for p in images], "voice": str(voice_path), "video": str(final), "thumbnail": str(thumb)}
        c = db(); c.execute("UPDATE jobs SET status='done', result=? WHERE id=?", (json.dumps(result), jid)); c.commit(); c.close(); return result
    except Exception as e:
        c = db(); c.execute("UPDATE jobs SET status='failed', error=? WHERE id=?", (str(e), jid)); c.commit(); c.close()
        return {"id": jid, "status": "failed", "error": str(e)}

EVERGREEN_TOPICS = [
    "Giant watermelon hydraulic press crush", "How the Great Pyramids were built",
    "A small kindness that changed a stranger's day", "Vice City neon street race at sunset",
    "The cold case solved by one DNA clue", "Giant ice block hydraulic press crush",
    "The lost city hidden in the jungle", "A father's silent sacrifice for his daughter",
    "Beach sunset showdown in Vice City", "The trial that changed America",
    "Giant pumpkin hydraulic press crush", "The temple that survived a thousand years",
]
TOPIC_ANGLES = ["the untold story", "what really happened", "the turning point", "the final result", "the hidden detail", "the full breakdown"]

def next_topic(seed: str = "", run_count: int = 0) -> str:
    """Lifetime topic supply: user queue first, then evergreen rotation so schedules never stop."""
    c = db(); row = c.execute("SELECT * FROM topics WHERE status='pending' ORDER BY id LIMIT 1").fetchone()
    if row:
        c.execute("UPDATE topics SET status='used', used_at=? WHERE id=?", (time.time(), row["id"])); c.commit(); c.close(); return row["topic"]
    used = c.execute("SELECT COUNT(*) FROM topics WHERE status='used'").fetchone()[0]
    if seed.strip():
        topic = f"{seed.strip().rstrip('.')}: {TOPIC_ANGLES[run_count % len(TOPIC_ANGLES)]}"
    else:
        base = EVERGREEN_TOPICS[used % len(EVERGREEN_TOPICS)]; angle = TOPIC_ANGLES[(used // len(EVERGREEN_TOPICS)) % len(TOPIC_ANGLES)]
        topic = base if used < len(EVERGREEN_TOPICS) else f"{base}: {angle}"
    c.execute("INSERT INTO topics(topic,status,created_at,used_at) VALUES(?,'used',?,?)", (topic, time.time(), time.time())); c.commit(); c.close(); return topic

@app.post("/api/topics")
def add_topic(x: TopicIn):
    c = db(); cur = c.execute("INSERT INTO topics(topic,created_at) VALUES(?,?)", (x.topic.strip(), time.time())); c.commit(); tid = cur.lastrowid; c.close(); return {"id": tid, "status": "pending"}

@app.get("/api/topics")
def list_topics():
    c = db(); rows = [dict(r) for r in c.execute("SELECT * FROM topics ORDER BY id DESC LIMIT 100")]; c.close(); return rows

@app.delete("/api/topics/{tid}")
def del_topic(tid: int):
    c = db(); c.execute("DELETE FROM topics WHERE id=?", (tid,)); c.commit(); c.close(); return {"ok": True}

def run_due_schedules() -> list:
    c = db(); on = (c.execute("SELECT value FROM settings WHERE key='automation'").fetchone() or ["off"])[0] == "on"
    rows = [dict(r) for r in c.execute("SELECT * FROM schedules WHERE enabled=1 ORDER BY id")] if on else []; c.close()
    out = []
    for s in rows:
        try: now = datetime.now(ZoneInfo(s["timezone"] or "Asia/Kolkata"))
        except Exception: now = datetime.now(ZoneInfo("Asia/Kolkata"))
        if now.strftime("%H:%M") == s["time_hhmm"] and (s.get("last_run") or "") != now.strftime("%Y-%m-%d"):
            c = db(); c.execute("UPDATE schedules SET last_run=?, run_count=COALESCE(run_count,0)+1 WHERE id=?", (now.strftime("%Y-%m-%d"), s["id"])); c.commit(); c.close()
            out.append(run_pipeline(next_topic(s.get("topic") or "", s.get("run_count") or 0)))
    return out

def scheduler_loop():
    while True:
        try: run_due_schedules()
        except Exception: pass
        time.sleep(30)

@app.on_event("startup")
def start_scheduler():
    threading.Thread(target=scheduler_loop, daemon=True).start()

@app.post("/api/caption/generate")
def caption_generate(x: CaptionIn): return caption_pack(x.topic, x.script)

@app.post("/api/thumbnail/generate")
def thumbnail_generate(x: ThumbnailIn):
    if not Path(x.image_path).exists(): raise HTTPException(400, "Image file not found")
    out = thumbnail_file(x.image_path, x.title, x.subtitle); save_content("thumbnail", x.title, str(out))
    return {"ok": True, "path": str(out)}

@app.post("/api/pipeline/run")
def pipeline_run(x: PipelineIn): return run_pipeline(x.topic, x.script, x.image_prompt, x.voice)

@app.post("/api/schedules/run-due")
def schedules_run_due(): return {"ran": run_due_schedules()}

@app.get("/api/accounts")
def list_accounts():
    c = db(); rows = [dict(r) for r in c.execute("SELECT * FROM accounts ORDER BY id")]; c.close()
    for r in rows: r["access_token"] = mask(r.get("access_token") or ""); r["refresh_token"] = mask(r.get("refresh_token") or "")
    return rows

@app.post("/api/accounts")
def add_account(x: AccountIn):
    status = "connected" if x.access_token else "pending_oauth"
    c = db(); cur = c.execute("INSERT INTO accounts(platform,name,external_id,status,access_token) VALUES(?,?,?,?,?)", (x.platform, x.name, x.external_id, status, x.access_token)); c.commit(); aid = cur.lastrowid; c.close()
    return {"id": aid, "status": status}

@app.delete("/api/accounts/{aid}")
def del_account(aid: int):
    c = db(); c.execute("DELETE FROM accounts WHERE id=?", (aid,)); c.commit(); c.close(); return {"ok": True}

@app.get("/api/oauth/{platform}/start")
def oauth_start(platform: str, redirect_uri: str = "http://localhost:8765/api/oauth/callback"):
    from urllib.parse import quote
    if platform in ("facebook", "meta", "instagram"):
        cid = os.getenv("META_APP_ID", "")
        if not cid: raise HTTPException(400, "Meta OAuth not configured. Create a Meta developer app and set META_APP_ID and META_APP_SECRET, then retry.")
        return {"auth_url": f"https://www.facebook.com/v19.0/dialog/oauth?client_id={cid}&redirect_uri={quote(redirect_uri)}&scope=pages_manage_posts,pages_read_engagement,pages_show_list"}
    if platform in ("youtube", "google"):
        cid = os.getenv("GOOGLE_CLIENT_ID", "")
        if not cid: raise HTTPException(400, "Google OAuth not configured. Create a Google OAuth client and set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET, then retry.")
        return {"auth_url": f"https://accounts.google.com/o/oauth2/v2/auth?client_id={cid}&redirect_uri={quote(redirect_uri)}&response_type=code&scope=https://www.googleapis.com/auth/youtube.upload&access_type=offline&prompt=consent"}
    raise HTTPException(400, "Supported OAuth platforms: facebook, youtube")

@app.get("/api/oauth/callback")
def oauth_callback(code: str = "", platform: str = "facebook", redirect_uri: str = "http://localhost:8765/api/oauth/callback"):
    if not code: raise HTTPException(400, "Missing OAuth code")
    if platform in ("facebook", "meta", "instagram"):
        cid, secret = os.getenv("META_APP_ID", ""), os.getenv("META_APP_SECRET", "")
        if not cid or not secret: raise HTTPException(400, "META_APP_ID/META_APP_SECRET not configured")
        r = httpx.Client(proxy=PROXY).get("https://graph.facebook.com/v19.0/oauth/access_token", params={"client_id": cid, "client_secret": secret, "redirect_uri": redirect_uri, "code": code}, timeout=30); r.raise_for_status()
        user_token = r.json()["access_token"]
        pages = httpx.Client(proxy=PROXY).get("https://graph.facebook.com/v19.0/me/accounts", params={"access_token": user_token}, timeout=30); pages.raise_for_status()
        c = db(); added = []
        for p in pages.json().get("data", []):
            cur = c.execute("INSERT INTO accounts(platform,name,external_id,status,access_token) VALUES('facebook',?,?,'connected',?)", (p.get("name", ""), p.get("id", ""), p.get("access_token", ""))); added.append(cur.lastrowid)
        c.commit(); c.close(); return {"connected_accounts": added}
    cid, secret = os.getenv("GOOGLE_CLIENT_ID", ""), os.getenv("GOOGLE_CLIENT_SECRET", "")
    if not cid or not secret: raise HTTPException(400, "GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET not configured")
    r = httpx.Client(proxy=PROXY).post("https://oauth2.googleapis.com/token", data={"code": code, "client_id": cid, "client_secret": secret, "redirect_uri": redirect_uri, "grant_type": "authorization_code"}, timeout=30); r.raise_for_status()
    tok = r.json(); ch = httpx.Client(proxy=PROXY).get("https://www.googleapis.com/youtube/v3/channels", params={"part": "snippet", "mine": "true"}, headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=30); ch.raise_for_status()
    items = ch.json().get("items", []); name = items[0]["snippet"]["title"] if items else "YouTube"; ext = items[0]["id"] if items else ""
    c = db(); cur = c.execute("INSERT INTO accounts(platform,name,external_id,status,access_token,refresh_token) VALUES('youtube',?,?,'connected',?,?)", (name, ext, tok["access_token"], tok.get("refresh_token", ""))); c.commit(); aid = cur.lastrowid; c.close()
    return {"connected_accounts": [aid]}

@app.post("/api/publish")
def publish(x: PublishIn):
    c = db(); a = c.execute("SELECT * FROM accounts WHERE id=?", (x.account_id,)).fetchone(); c.close()
    if not a: raise HTTPException(404, "Account not found")
    if not a["access_token"]: raise HTTPException(400, "Account is not connected. Complete OAuth for this account first; no publish was attempted.")
    p = Path(x.path)
    if not p.exists(): raise HTTPException(400, "Media file not found")
    is_video = p.suffix.lower() in (".mp4", ".mov", ".webm")
    try:
        if a["platform"] == "facebook":
            if is_video:
                with open(p, "rb") as f: r = httpx.Client(proxy=PROXY).post(f"https://graph.facebook.com/v19.0/{a['external_id']}/videos", data={"description": x.caption, "access_token": a["access_token"]}, files={"source": f}, timeout=300)
            else:
                with open(p, "rb") as f: r = httpx.Client(proxy=PROXY).post(f"https://graph.facebook.com/v19.0/{a['external_id']}/photos", data={"caption": x.caption, "access_token": a["access_token"]}, files={"source": f}, timeout=300)
            r.raise_for_status(); out = r.json()
        elif a["platform"] == "youtube":
            if not is_video: raise HTTPException(400, "YouTube publish needs a video file")
            meta = {"snippet": {"title": x.title or x.caption[:90] or "AutoMan AI video", "description": x.caption}, "status": {"privacyStatus": "public"}}
            init = httpx.Client(proxy=PROXY).post("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status", headers={"Authorization": f"Bearer {a['access_token']}", "Content-Type": "application/json", "X-Upload-Content-Type": "video/mp4"}, json=meta, timeout=60); init.raise_for_status()
            up = httpx.Client(proxy=PROXY).put(init.headers["Location"], content=p.read_bytes(), headers={"Content-Type": "video/mp4"}, timeout=600); up.raise_for_status(); out = up.json()
        else:
            raise HTTPException(400, f"Publish not implemented for platform {a['platform']} yet")
    except HTTPException: raise
    except Exception as e: raise HTTPException(502, f"Publish failed: {e}")
    c = db(); c.execute("UPDATE content SET status='published' WHERE path=?", (str(p),)); c.execute("INSERT INTO jobs(kind,status,payload,result,created_at) VALUES('publish','done',?,?,?)", (x.model_dump_json(), json.dumps(out), time.time())); c.commit(); c.close()
    return {"ok": True, "result": out}

@app.get("/api/content")
def content():
    c = db(); rows = [dict(r) for r in c.execute("SELECT * FROM content ORDER BY id DESC LIMIT 100")]; c.close(); return rows

app.mount("/web", StaticFiles(directory=str(BASE / "web")), name="web")

@app.get("/")
def index(): return FileResponse(BASE / "web" / "index.html")
