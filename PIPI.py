"""
PIPI v9.0 — TUI музыкальный плеер
GitHub: https://github.com/vovapro01345/pipi
Запуск: python PIPI.py [--config path/to/config.json]
EXE:    pipi.exe [--config path/to/config.json]
"""
import os, sys, io, time, math, json, sqlite3, socket, ssl, hashlib
import threading, subprocess, datetime, tempfile, logging, argparse
from dataclasses import dataclass
from urllib.parse import quote
from concurrent.futures import ThreadPoolExecutor
from shutil import which
from PIL import Image

VERSION = "9.0"

# ── multiprocessing support (нужно для PyInstaller) ──
import multiprocessing
try:
    multiprocessing.freeze_support()
except Exception:
    pass

os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

# ═══════════════════ КОНФИГ ═══════════════════
def _app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

APP_DIR = _app_dir()
DEFAULT_CONFIG = os.path.join(APP_DIR, "config.json")

_DEFAULTS = {
    "root_dir":     os.path.join(os.path.expanduser("~"), "Music", "PIPI"),
    "worker_host":  "jolly-frog-733a.vovapro013456.workers.dev",
    "profile_url":  "https://soundcloud.com/vova-37171671",
    "mitm_host":    "127.0.0.1",
    "mitm_port":    8888,
    "seek_step":    5,
    "log_level":    "INFO",
}

def load_config(path: str) -> dict:
    cfg = dict(_DEFAULTS)
    if not os.path.exists(path):
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(_DEFAULTS, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[config] cannot write {path}: {e}")
        return cfg
    try:
        with open(path, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        cfg.update({k: v for k, v in loaded.items() if k in _DEFAULTS})
    except Exception as e:
        print(f"[config] {e}")
    return cfg

# Парсим CLI ДО инициализации ROOT_DIR
_parser = argparse.ArgumentParser(add_help=False)
_parser.add_argument("--config", default=DEFAULT_CONFIG)
_known, _ = _parser.parse_known_args()
CONFIG_FILE = _known.config
CONFIG = load_config(CONFIG_FILE)

ROOT_DIR    = CONFIG["root_dir"]
DB_FILE     = os.path.join(ROOT_DIR, "pipi.db")
COVERS_DIR  = os.path.join(ROOT_DIR, ".covers")
THEMES_DIR  = os.path.join(ROOT_DIR, ".themes")
CERT_FILE   = os.path.join(ROOT_DIR, "cert.pem")
KEY_FILE    = os.path.join(ROOT_DIR, "key.pem")
LOG_FILE    = os.path.join(APP_DIR, "pipi.log")
MITM_HOST   = CONFIG["mitm_host"]
MITM_PORT   = int(CONFIG["mitm_port"])
WORKER_HOST = CONFIG["worker_host"]
SEEK_STEP   = int(CONFIG["seek_step"])

# ── logging ──
logging.basicConfig(
    level=getattr(logging, CONFIG.get("log_level", "INFO")),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout) if not getattr(sys, "frozen", False) else logging.NullHandler(),
    ],
)
log = logging.getLogger("pipi")

AUDIO_EXTS   = {".mp3",".m4a",".opus",".ogg",".flac",".wav",".aac",".webm"}
BG_COLOR     = (6, 6, 10)

_show_placeholder = False

# ═══════════════════ I18N ═══════════════════
I18N = {
 "ru": {"pl":"Плейлисты","tr":"Треки","fav":"★ Избранное","q":"Очередь",
        "rec":"Недавно","top":"Топ","smart":"Умные","mypl":"Мои плейлисты",
        "cover_qual":"Качество обложки","theme":"Тема","lang":"Язык",
        "vol":"Громкость","spin":"Вращение","speed":"Скорость","rep":"Повтор",
        "vis":"Визуализатор","save":"Сохранить",
        "norm":"Нормализация","welcome":"Добро пожаловать в PIPI!",
        "prof":"Ссылка профиля SoundCloud:","start":"Начать",
        "ndesc":"(без описания)","off":"Выкл","on":"Вкл","one":"Один","all":"Все",
        "search":"Поиск","close":"Закрыть","placeholder":"Плейсхолдер",
        "settings":"Настройки","custom_cover":"Путь к своей обложке (пусто = удалить):",
        "cover_set":"Обложка установлена","cover_removed":"Обложка удалена",
        "cover_bad":"Не удалось открыть картинку","pick_track":"Сначала выбери трек",
        "no_ytdlp":"yt-dlp не найден (см. README)"},
 "en": {"pl":"Playlists","tr":"Tracks","fav":"★ Favorites","q":"Queue",
        "rec":"Recent","top":"Top","smart":"Smart","mypl":"My playlists",
        "cover_qual":"Cover quality","theme":"Theme","lang":"Language",
        "vol":"Volume","spin":"Spin","speed":"Speed","rep":"Repeat",
        "vis":"Visualizer","save":"Save",
        "norm":"Normalize","welcome":"Welcome to PIPI!",
        "prof":"SoundCloud profile URL:","start":"Start",
        "ndesc":"(no description)","off":"Off","on":"On","one":"One","all":"All",
        "search":"Search","close":"Close","placeholder":"Placeholder",
        "settings":"Settings","custom_cover":"Custom cover path (empty = remove):",
        "cover_set":"Cover set","cover_removed":"Cover removed",
        "cover_bad":"Failed to open image","pick_track":"Select a track first",
        "no_ytdlp":"yt-dlp not found (see README)"},
}
def _(key, lang="ru"): return I18N.get(lang, {}).get(key, key)

# ═══════════════════ ТЕМЫ ═══════════════════
BUILTIN_THEMES = {
 "dracula":  dict(bg="#282a36", fg="#f8f8f2", p="#bd93f9", a="#ff79c6", d="#6272a4"),
 "nord":     dict(bg="#2e3440", fg="#d8dee9", p="#88c0d0", a="#b48ead", d="#4c566a"),
 "gruvbox":  dict(bg="#282828", fg="#ebdbb2", p="#d79921", a="#b8bb26", d="#504945"),
 "tokyo":    dict(bg="#1a1b26", fg="#c0caf5", p="#7aa2f7", a="#bb9af7", d="#414868"),
 "solarized":dict(bg="#002b36", fg="#839496", p="#268bd2", a="#2aa198", d="#586e75"),
 "monokai":  dict(bg="#272822", fg="#f8f8f2", p="#f92672", a="#a6e22e", d="#75715e"),
}
def load_themes():
    os.makedirs(THEMES_DIR, exist_ok=True)
    th = dict(BUILTIN_THEMES)
    for f in os.listdir(THEMES_DIR):
        if f.endswith(".json"):
            try:
                d = json.load(open(os.path.join(THEMES_DIR, f), encoding="utf-8"))
                if all(k in d for k in ("bg","fg","p","a")): th[f[:-5]] = d
            except Exception: pass
    return th
def theme_css(name):
    t = load_themes().get(name, BUILTIN_THEMES["dracula"])
    return f"""
    Screen {{ background: {t['bg']}; color: {t['fg']}; }}
    #left,#center,#right {{ border: solid {t['p']}; }}
    #left:focus-within,#center:focus-within {{ border: solid {t['a']}; }}
    .panel-title {{ color: {t['a']}; text-style: bold; }}
    #desc {{ color: {t['d']}; }}
    #player-bar {{ background: {t['bg']}; }}
    """

# ═══════════════════ STORE ═══════════════════
class Store:
    def __init__(self, path):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        c = self.conn.cursor()
        for sql in [
            "CREATE TABLE IF NOT EXISTS tracks(path TEXT PRIMARY KEY,title TEXT,artist TEXT,album TEXT,duration REAL,mtime REAL,added TEXT)",
            "CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT)",
            "CREATE TABLE IF NOT EXISTS favorites(path TEXT PRIMARY KEY,added TEXT)",
            "CREATE TABLE IF NOT EXISTS stats(path TEXT PRIMARY KEY,plays INTEGER DEFAULT 0,last_played TEXT,total_sec REAL DEFAULT 0)",
            "CREATE TABLE IF NOT EXISTS user_playlists(name TEXT PRIMARY KEY,tracks TEXT)",
        ]: c.execute(sql)
        self.conn.commit()
        self._meta_cache: dict[str, tuple] = {}
        self._refresh_meta()

    def _refresh_meta(self):
        rows = self._q("SELECT path,title,artist,duration FROM tracks").fetchall()
        self._meta_cache = {r[0]: (r[1], r[2], r[3]) for r in rows}
    def _q(self, sql, p=()):
        with self._lock: return self.conn.execute(sql, p)
    def _c(self):
        with self._lock: self.conn.commit()

    def get(self, k, d=None):
        r = self._q("SELECT value FROM settings WHERE key=?", (k,)).fetchone()
        return json.loads(r[0]) if r else d
    def set(self, k, v):
        self._q("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (k, json.dumps(v))); self._c()

    def track_meta(self, path):
        return self._meta_cache.get(path)
    def upsert_track(self, path, title, artist, album, dur, mtime):
        self._q("INSERT OR REPLACE INTO tracks(path,title,artist,album,duration,mtime,added) "
                "VALUES(?,?,?,?,?,?,COALESCE((SELECT added FROM tracks WHERE path=?),?))",
                (path,title,artist,album,dur,mtime,path,datetime.datetime.now().isoformat()))
        self._c()
        self._meta_cache[path] = (title, artist, dur)

    def all_paths(self):
        return [r[0] for r in self._q("SELECT path FROM tracks ORDER BY artist,title").fetchall()
                if os.path.exists(r[0])]
    def search(self, q, limit=300):
        pat = f"%{q}%"
        return [r[0] for r in self._q("SELECT path FROM tracks WHERE title LIKE ? OR artist LIKE ? OR album LIKE ? ORDER BY title LIMIT ?",
                                      (pat,pat,pat,limit)).fetchall() if os.path.exists(r[0])]

    def is_fav(self, p):
        return self._q("SELECT 1 FROM favorites WHERE path=?", (p,)).fetchone() is not None
    def toggle_fav(self, p):
        if self.is_fav(p): self._q("DELETE FROM favorites WHERE path=?", (p,))
        else: self._q("INSERT INTO favorites(path,added) VALUES(?,?)", (p, datetime.datetime.now().isoformat()))
        self._c(); return self.is_fav(p)
    def favs(self):
        return [r[0] for r in self._q("SELECT path FROM favorites ORDER BY added DESC").fetchall()
                if os.path.exists(r[0])]

    def record_play(self, p, sec):
        now = datetime.datetime.now().isoformat()
        self._q("""INSERT INTO stats(path,plays,last_played,total_sec) VALUES(?,1,?,?)
            ON CONFLICT(path) DO UPDATE SET plays=plays+1,last_played=?,total_sec=total_sec+?""",
                (p,now,sec,now,sec)); self._c()
    def plays(self, p):
        r = self._q("SELECT plays FROM stats WHERE path=?", (p,)).fetchone()
        return r[0] if r else 0
    def recent(self, n=100):
        return [r[0] for r in self._q("SELECT path FROM stats WHERE last_played IS NOT NULL ORDER BY last_played DESC LIMIT ?", (n,)).fetchall() if os.path.exists(r[0])]
    def top(self, n=100):
        return [r[0] for r in self._q("SELECT path FROM stats WHERE plays>0 ORDER BY plays DESC LIMIT ?", (n,)).fetchall() if os.path.exists(r[0])]

    def my_playlists(self):
        return [r[0] for r in self._q("SELECT name FROM user_playlists ORDER BY name").fetchall()]
    def get_mypl(self, name):
        r = self._q("SELECT tracks FROM user_playlists WHERE name=?", (name,)).fetchone()
        return json.loads(r[0]) if r else []
    def save_mypl(self, name, tracks):
        self._q("INSERT OR REPLACE INTO user_playlists(name,tracks) VALUES(?,?)", (name, json.dumps(tracks))); self._c()

    def close(self):
        try: self.conn.close()
        except Exception: pass

# ═══════════════════ TRACK ═══════════════════
from mutagen import File as MutaFile
from mutagen.id3 import APIC

@dataclass
class Track:
    path: str = ""
    title: str = ""
    artist: str = ""
    duration: float = 0.0
    description: str = ""

def is_audio(n): return os.path.splitext(n)[1].lower() in AUDIO_EXTS
def fmt_dur(s):
    s = int(max(0, s)); return f"{s // 60}:{s % 60:02d}"

def load_track(path):
    title = os.path.basename(path).rsplit(".", 1)[0]
    try:
        a = MutaFile(path, easy=True)
        if a is None: return Track(path=path, title=title)
        def g(*keys):
            for k in keys:
                v = a.get(k)
                if v: return v[0] if isinstance(v, list) else str(v)
            return ""
        return Track(path=path, title=g("title") or title,
                     artist=g("artist","albumartist"),
                     duration=getattr(a.info,"length",0),
                     description=g("comment","description"))
    except Exception:
        return Track(path=path, title=title)

_track_cache: dict[str, tuple[float, Track]] = {}
_track_lock = threading.Lock()

def load_track_cached(path):
    try: mt = os.path.getmtime(path)
    except OSError:
        return Track(path=path, title=os.path.basename(path).rsplit(".", 1)[0])
    with _track_lock:
        c = _track_cache.get(path)
        if c and c[0] == mt: return c[1]
    t = load_track(path)
    with _track_lock:
        if len(_track_cache) > 2000:
            for k in list(_track_cache.keys())[:500]: del _track_cache[k]
        _track_cache[path] = (mt, t)
    return t

# ═══════════════════ FFMPEG ═══════════════════
_FF = None
def ffmpeg_bin():
    """Ищет ffmpeg в порядке: env → bundled → imageio-ffmpeg → PATH."""
    global _FF
    if _FF is not None: return _FF

    p = os.environ.get("PIPI_FFMPEG")
    if p and os.path.exists(p):
        _FF = p; log.info("ffmpeg (env): %s", p); return _FF

    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
        for name in ("ffmpeg.exe", "bin/ffmpeg.exe", "_internal/ffmpeg.exe"):
            c = os.path.join(base, name.replace("/", os.sep))
            if os.path.exists(c):
                _FF = c; log.info("ffmpeg (bundled): %s", c); return _FF

    try:
        import imageio_ffmpeg
        _FF = imageio_ffmpeg.get_ffmpeg_exe(); log.info("ffmpeg (imageio): %s", _FF); return _FF
    except Exception:
        pass

    p = which("ffmpeg")
    if p: _FF = p; log.info("ffmpeg (PATH): %s", p); return _FF

    log.warning("ffmpeg not found"); _FF = False; return False

# ═══════════════════ YT-DLP ═══════════════════
def _find_ytdlp():
    """Возвращает (mode, exe_path). mode ∈ {'exe','module',None}."""
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
        for rel in ("yt-dlp.exe", "bin/yt-dlp.exe", "_internal/yt-dlp.exe"):
            p = os.path.join(base, rel.replace("/", os.sep))
            if os.path.exists(p): return ("exe", p)
        p = which("yt-dlp")
        return ("exe", p) if p else (None, None)
    try:
        import yt_dlp  # noqa: F401
        return ("module", None)
    except ImportError:
        p = which("yt-dlp")
        return ("exe", p) if p else (None, None)

YTDLP_MODE, YTDLP_EXE = _find_ytdlp()

def ytdlp_available(): return YTDLP_MODE is not None

def _ytdlp_base():
    if YTDLP_MODE == "exe": return [YTDLP_EXE]
    return [sys.executable, "-m", "yt_dlp"]

def auto_update_ytdlp():
    """Только в обычном скрипт-режиме. В EXE не работает."""
    if getattr(sys, "frozen", False): return
    if YTDLP_MODE != "module": return
    try:
        subprocess.run([sys.executable,"-m","pip","install","-U","yt-dlp","-q"],
                       capture_output=True, timeout=120)
    except Exception as e:
        log.debug("auto_update_ytdlp: %s", e)

# ═══════════════════ 3D-ГЕОМЕТРИЯ ═══════════════════
def rotate_y(arr, angle_deg, persp=2.5):
    if abs(angle_deg) < 0.3: return arr
    h, w = arr.shape[:2]
    a = math.radians(angle_deg); ca, sa = math.cos(a), math.sin(a)
    if abs(ca) < 0.05: return np.zeros_like(arr)
    cx, d = w/2.0, w*persp
    X = np.arange(w, dtype=np.float32); U = X - cx
    den = ca*d - U*sa; den = np.where(np.abs(den)<1e-3, 1e-3, den)
    src = cx + U*d/den
    x0 = np.floor(src).astype(np.int32)
    ok = (x0>=0) & (x0<w-1); x0 = np.clip(x0, 0, w-2)
    fx = (src - x0).astype(np.float32)
    aa = arr[:, x0].astype(np.float32); bb = arr[:, x0+1].astype(np.float32)
    out = aa*(1-fx)[None,:,None] + bb*fx[None,:,None]
    out *= ok[None,:,None]
    return out.astype(np.uint8)

def hsv_rgb(h, s, v):
    h = h % 360; c = v*s; x = c*(1-abs((h/60)%2-1)); m = v-c
    if h<60: r,g,b=c,x,0
    elif h<120: r,g,b=x,c,0
    elif h<180: r,g,b=0,c,x
    elif h<240: r,g,b=0,x,c
    elif h<300: r,g,b=x,0,c
    else: r,g,b=c,0,x
    return (int((r+m)*255),int((g+m)*255),int((b+m)*255))

def make_placeholder(title, artist, w, h):
    hv = int(hashlib.md5((title+"|"+artist).encode()).hexdigest()[:8], 16)
    h1 = hv%360; h2 = (h1+60+(hv>>8)%90)%360
    c1 = np.array(hsv_rgb(h1,0.6,0.55), dtype=np.float32)
    c2 = np.array(hsv_rgb(h2,0.8,0.28), dtype=np.float32)
    t = np.linspace(0,1,h).reshape(-1,1,1)
    img = c1*(1-t)+c2*t; img = np.broadcast_to(img, (h,w,3)).copy()
    yy,xx = np.mgrid[0:h,0:w]
    dist = np.sqrt(((yy-h/2)/(h/2))**2 + ((xx-w/2)/(w/2))**2)
    img *= np.clip(1.1-dist*0.7, 0.25, 1.0)[:,:,None]
    return Image.fromarray(img.astype(np.uint8))

# ═══════════════════ ОБЛОЖКИ ═══════════════════
def cover_cache_path(path):
    hv = hashlib.md5(os.path.abspath(path).encode()).hexdigest()
    return os.path.join(COVERS_DIR, hv+".png")

def extract_cover_from_tags(path):
    try:
        a = MutaFile(path)
        if a and a.tags:
            for tag in getattr(a.tags, "values", lambda: [])():
                if isinstance(tag, APIC):
                    return Image.open(io.BytesIO(tag.data))
            if hasattr(a.tags, "get"):
                cov = a.tags.get("covr")
                if cov: return Image.open(io.BytesIO(bytes(cov[0])))
    except Exception: pass
    folder = os.path.dirname(path)
    for n in ("cover.jpg","folder.jpg","album.jpg","front.jpg","cover.png"):
        p = os.path.join(folder, n)
        if os.path.exists(p):
            try: return Image.open(p)
            except Exception: pass
    try:
        for f in os.listdir(folder):
            if f.lower().endswith((".jpg",".jpeg",".png")):
                try: return Image.open(os.path.join(folder,f))
                except Exception: continue
    except Exception: pass
    return None

_cover_mem: dict[tuple[str,int], Image.Image | None] = {}
_cover_mem_lock = threading.Lock()

def get_cover_disk(path, quality=80):
    key = (path, quality)
    with _cover_mem_lock:
        if key in _cover_mem: return _cover_mem[key]

    os.makedirs(COVERS_DIR, exist_ok=True)
    cache = cover_cache_path(path)
    img = None

    if os.path.exists(cache):
        try: img = Image.open(cache).convert("RGB")
        except Exception:
            try: os.remove(cache)
            except Exception: pass
            img = None

    if img is None:
        img = extract_cover_from_tags(path)
        if img is not None:
            img = img.convert("RGB")
            size = int(200 + quality * 2.5)
            img = img.resize((size, size), Image.LANCZOS)
            try: img.save(cache, "PNG", optimize=True)
            except Exception as e: log.debug("save cover: %s", e)

    if img is None and _show_placeholder:
        t = load_track_cached(path)
        img = make_placeholder(t.title or "?", t.artist or "?", 400, 400)

    with _cover_mem_lock:
        if len(_cover_mem) > 100:
            for k in list(_cover_mem.keys())[:20]: del _cover_mem[k]
        _cover_mem[key] = img
    return img

def set_custom_cover(path, image_path):
    cache = cover_cache_path(path)
    if not image_path:
        if os.path.exists(cache):
            try: os.remove(cache)
            except Exception: return False
        with _cover_mem_lock:
            for k in [k for k in _cover_mem if k[0] == path]: del _cover_mem[k]
        return True
    try:
        img = Image.open(image_path).convert("RGB")
        img = img.resize((400, 400), Image.LANCZOS)
        os.makedirs(COVERS_DIR, exist_ok=True)
        img.save(cache, "PNG", optimize=True)
        with _cover_mem_lock:
            for k in [k for k in _cover_mem if k[0] == path]: del _cover_mem[k]
        return True
    except Exception:
        return False

# ═══════════════════ RENDERER ═══════════════════
class CoverRenderer:
    def __init__(self, w, h, quality=80):
        self.w, self.h = w, h
        self.px_h = h * 2
        self.quality = quality
        self._src: dict[str, Image.Image | None] = {}
        self._src_arr: dict[str, np.ndarray] = {}
        self._cache: dict[tuple[str,int], Text] = {}
        self._styles: dict[tuple,str] = {}
        self._max = 400
        self._base_angle = 0.0
        self._spin_start = None
        self._spin_speed = 45.0

    def start_spin(self, speed=None):
        if speed is not None:
            if self._spin_start is not None: self._base_angle = self.current_angle()
            self._spin_speed = speed
        if self._spin_start is None: self._spin_start = time.monotonic()
    def stop_spin(self):
        if self._spin_start is not None:
            self._base_angle = self.current_angle(); self._spin_start = None
    def is_spinning(self): return self._spin_start is not None
    def current_angle(self):
        if self._spin_start is None: return self._base_angle
        return (self._base_angle + (time.monotonic()-self._spin_start)*self._spin_speed) % 360

    def _style(self, fg, bg):
        fq = (fg[0]&0xFC, fg[1]&0xFC, fg[2]&0xFC)
        bq = (bg[0]&0xFC, bg[1]&0xFC, bg[2]&0xFC)
        k = (fq, bq); s = self._styles.get(k)
        if s is None:
            s = f"rgb({fq[0]},{fq[1]},{fq[2]}) on rgb({bq[0]},{bq[1]},{bq[2]})"
            if len(self._styles) > 4000: self._styles.clear()
            self._styles[k] = s
        return s

    def _prep(self, path):
        if path in self._src: return self._src[path]
        img = get_cover_disk(path, self.quality)
        if img is None:
            self._src[path] = None; return None
        ww, wh = self.w*2, self.px_h*2
        r = img.width / img.height
        if r > ww/wh:
            nh = max(1, int(ww/r)); img = img.resize((ww, nh), Image.LANCZOS)
        else:
            nw = max(1, int(wh*r)); img = img.resize((nw, wh), Image.LANCZOS)
        self._src[path] = img; self._src_arr[path] = np.asarray(img)
        return img

    def _to_text(self, img):
        arr = np.asarray(img.convert("RGB")); t = Text(); t.no_wrap = True
        w = self.w
        for y in range(0, self.px_h-1, 2):
            rt = arr[y]; rb = arr[y+1]
            prev_style = None; run_start = 0
            for x in range(w):
                top = (int(rt[x,0]), int(rt[x,1]), int(rt[x,2]))
                bot = (int(rb[x,0]), int(rb[x,1]), int(rb[x,2]))
                style = self._style(top, bot)
                if style != prev_style:
                    if prev_style is not None:
                        t.append("▀"*(x-run_start), style=prev_style)
                    prev_style = style; run_start = x
            if prev_style is not None:
                t.append("▀"*(w-run_start), style=prev_style)
            t.append("\n")
        return t

    def render(self, path, angle=None):
        if angle is None: angle = self.current_angle()
        ai = int(round(angle)) % 360
        key = (path, ai)
        if key in self._cache: return self._cache[key]
        src = self._prep(path)
        if src is None:
            txt = Text("\n\n" + " " * (self.w // 2 - 8) + "— нет обложки —",
                       style="dim italic")
            self._cache[key] = txt
            return txt
        img = Image.fromarray(rotate_y(self._src_arr[path], ai)) if ai != 0 else src
        canvas = Image.new("RGB", (self.w, self.px_h), BG_COLOR)
        rw, rh = img.size
        sc = min(self.w/rw, self.px_h/rh, 1.0)
        if sc < 1.0:
            rw, rh = max(1,int(rw*sc)), max(1,int(rh*sc))
            img = img.resize((rw, rh), Image.LANCZOS)
        canvas.paste(img, ((self.w-img.width)//2, (self.px_h-img.height)//2))
        text = self._to_text(canvas)
        if len(self._cache) > self._max:
            for k in list(self._cache.keys())[:self._max//4]: del self._cache[k]
        self._cache[key] = text
        return text

    def invalidate_path(self, path):
        self._src.pop(path, None); self._src_arr.pop(path, None)
        for k in [k for k in self._cache if k[0] == path]: del self._cache[k]

    def set_quality(self, q):
        if q != self.quality:
            self.quality = q
            self._src.clear(); self._src_arr.clear(); self._cache.clear()

# ═══════════════════ SPECTRUM ═══════════════════
class Spectrum:
    BARS = 48; FRAME_SEC = 0.05; MAX_CACHE = 50
    def __init__(self):
        self._cache: dict[str, np.ndarray | None] = {}
        self._pending: set[str] = set()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fft")

    def _compute(self, path):
        ff = ffmpeg_bin()
        if not ff: return None
        try:
            sr = 22050
            r = subprocess.run([ff,"-i",path,"-f","s16le","-ac","1","-ar",str(sr),"-"],
                               capture_output=True, timeout=60)
            pcm = np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32)/32768.0
            win = int(sr*self.FRAME_SEC); n = len(pcm)//win
            if n == 0: return None
            out = np.zeros((self.BARS, n), dtype=np.float32)
            freqs = np.fft.rfftfreq(win, 1/sr)
            edges = np.geomspace(50, sr/2, self.BARS+1)
            hann = np.hanning(win)
            for i in range(n):
                seg = pcm[i*win:(i+1)*win]*hann
                spec = np.abs(np.fft.rfft(seg))
                for b in range(self.BARS):
                    m = (freqs >= edges[b]) & (freqs < edges[b+1])
                    out[b, i] = np.log1p(spec[m].mean() if m.any() else 0)
            mx = out.max()
            if mx > 0: out /= mx
            return out
        except Exception: return None

    def _bg(self, path):
        try:
            result = self._compute(path)
            with self._lock:
                if len(self._cache) > self.MAX_CACHE:
                    for k in list(self._cache.keys())[:self.MAX_CACHE//4]:
                        del self._cache[k]
                self._cache[path] = result
        finally:
            with self._lock: self._pending.discard(path)

    def bars_at(self, path, position, height=8):
        with self._lock:
            if path in self._cache: spec = self._cache[path]
            elif path not in self._pending:
                self._pending.add(path); self._pool.submit(self._bg, path); return None
            else: return None
        if spec is None: return None
        idx = int(position/self.FRAME_SEC)
        if idx < 0 or idx >= spec.shape[1]: return None
        col = spec[:, idx]; chars = " ▁▂▃▄▅▆▇█"
        return "\n".join(
            "".join(chars[min(8,int(v*height+0.5)) if v>=y/height else 0] for v in col)
            for y in range(height,0,-1))

# ═══════════════════ PLAYER ═══════════════════
import pygame

class Player:
    def __init__(self, store):
        pygame.mixer.init(frequency=44100, size=-16, channels=2)
        self.store = store
        vol = store.get("volume", 1.0)
        try: vol = float(vol)
        except Exception: vol = 1.0
        if vol <= 0.0:
            vol = 1.0
            store.set("volume", vol)
        pygame.mixer.music.set_volume(vol)

        self.path = None
        self.duration = 0.0
        self.state = "stopped"
        self._tmp = None
        self._tmp_path = None
        self._tmp_speed = None
        self._seek_base = 0.0
        self._played_sec = 0.0
        self._crossfade = float(store.get("crossfade", 0.0) or 0.0)
        self._repeat = store.get("repeat", "off") or "off"
        self._speed = float(store.get("speed", 1.0) or 1.0)
        self._fade_gen = 0

    def _cleanup_tmp(self):
        if self._tmp and os.path.exists(self._tmp):
            try: os.remove(self._tmp)
            except Exception: pass
        self._tmp = None
        self._tmp_path = None
        self._tmp_speed = None

    def _speed_file(self, path):
        if abs(self._speed - 1.0) < 0.01:
            if self._tmp and self._tmp_path and self._tmp_path != path:
                self._cleanup_tmp()
            return path
        if (self._tmp and os.path.exists(self._tmp)
                and self._tmp_path == path
                and abs((self._tmp_speed or 0) - self._speed) < 0.01):
            return self._tmp
        self._cleanup_tmp()
        ff = ffmpeg_bin()
        if not ff: return path
        try:
            key = hashlib.md5((path + "|" + str(self._speed)).encode()).hexdigest()[:10]
            tmp = os.path.join(tempfile.gettempdir(), f"pipi_{key}.mp3")
            subprocess.run([ff, "-y", "-i", path, "-filter:a", f"atempo={self._speed}",
                            "-b:a", "192k", tmp], capture_output=True, check=True, timeout=180)
            self._tmp = tmp
            self._tmp_path = path
            self._tmp_speed = self._speed
            return tmp
        except Exception:
            return path

    def _start_fade(self, target, cf):
        self._fade_gen += 1
        my_gen = self._fade_gen
        def fade():
            steps = 10
            delay = cf / steps
            for i in range(1, steps + 1):
                time.sleep(delay)
                if self._fade_gen != my_gen:
                    return
                try:
                    pygame.mixer.music.set_volume(target * i / steps)
                except Exception:
                    return
        threading.Thread(target=fade, daemon=True).start()

    def play(self, path, duration=0.0):
        self._seek_base = 0.0
        self._played_sec = 0.0
        self._fade_gen += 1
        file_ = self._speed_file(path)
        target = self.store.get("volume", 1.0)
        try: target = float(target)
        except Exception: target = 1.0
        if target <= 0.0:
            target = 1.0
            self.store.set("volume", target)
        cf = self._crossfade
        try:
            pygame.mixer.music.load(file_)
            if cf > 0:
                pygame.mixer.music.set_volume(0.0)
                pygame.mixer.music.play()
                self._start_fade(target, cf)
            else:
                pygame.mixer.music.set_volume(target)
                pygame.mixer.music.play()
            self.path = path
            self.duration = duration
            self.state = "playing"
            return True
        except Exception as e:
            log.error("play: %s", e)
            return False

    def seek(self, sec):
        if not self.path or self.duration <= 0: return False
        t = max(0.0, min(sec, self.duration - 0.5))
        file_ = self._speed_file(self.path)
        was_paused = self.state == "paused"
        try:
            pygame.mixer.music.load(file_)
            pygame.mixer.music.play(start=t)
            self._seek_base = t
            if self._played_sec < t:
                self._played_sec = t
            if was_paused:
                pygame.mixer.music.pause()
                self.state = "paused"
            else:
                self.state = "playing"
            return True
        except Exception:
            return False

    def seek_rel(self, d): return self.seek(self.position() + d)

    def toggle_pause(self):
        if self.state == "playing":
            pygame.mixer.music.pause(); self.state = "paused"
        elif self.state == "paused":
            pygame.mixer.music.unpause(); self.state = "playing"

    def stop(self):
        pos = 0.0
        if self.path:
            pos = max(self._played_sec, self.position() if self.state == "playing" else 0.0)
        if self.path and pos > 5:
            try: self.store.record_play(self.path, pos)
            except Exception: pass
        self._fade_gen += 1
        try: pygame.mixer.music.stop()
        except Exception: pass
        self.state = "stopped"
        self.path = None
        self._played_sec = 0.0
        self._cleanup_tmp()

    def position(self):
        if self.state == "stopped" or not self.path: return 0.0
        try: ms = pygame.mixer.music.get_pos()
        except Exception: return self._seek_base
        if ms < 0: return self._seek_base
        return min(self._seek_base + ms / 1000.0, self.duration)

    def is_finished(self):
        if self.state != "playing" or not self.path: return False
        try:
            if not pygame.mixer.music.get_busy():
                if self.duration > 0:
                    self._played_sec = self.duration
                return True
        except Exception:
            pass
        return False

    def volume(self, v=None):
        if v is not None:
            v = max(0.0, min(1.0, v))
            pygame.mixer.music.set_volume(v)
            self.store.set("volume", v)
        return pygame.mixer.music.get_volume()

    def speed(self, v=None):
        if v is not None:
            self._speed = float(v)
            self.store.set("speed", self._speed)
        return self._speed

    def repeat(self, v=None):
        if v is not None:
            self._repeat = v
            self.store.set("repeat", v)
        return self._repeat

# ═══════════════════ DOWNLOADER ═══════════════════
class Downloader:
    def __init__(self, store):
        self.store = store
        self.proxy = f"http://{MITM_HOST}:{MITM_PORT}"
        self.profile = store.get("profile_url", CONFIG["profile_url"])

    def _cmd(self, extra):
        if not ytdlp_available():
            return None
        base = _ytdlp_base() + [
            "--yes-playlist",
            "-f","bestaudio[ext=m4a]/bestaudio/best",
            "--extract-audio","--audio-format","mp3","--audio-quality","0",
            "--output", os.path.join(ROOT_DIR,"%(playlist)s","%(playlist_index)02d - %(title)s.%(ext)s"),
            "--windows-filenames","--download-archive", os.path.join(ROOT_DIR,"archive.txt"),
            "--embed-metadata","--embed-thumbnail","--convert-thumbnails","jpg","--add-metadata",
            "--parse-metadata","%(uploader)s:%(meta_artist)s",
            "--parse-metadata","%(playlist_index)s:%(meta_track)s",
            "--concurrent-fragments","4","--socket-timeout","180",
            "--retries","10","--fragment-retries","10","--retry-sleep","5",
            "--no-abort-on-error","--break-on-reject","--continue",
            "--no-check-certificates","--newline","--proxy",self.proxy,
        ]
        ff = ffmpeg_bin()
        if ff: base += ["--ffmpeg-location", ff]
        if self.store.get("normalize", True):
            base += ["--postprocessor-args","ExtractAudio+ffmpeg:-af loudnorm=I=-14:TP=-1.5:LRA=11"]
        return base + extra

    def list_playlists(self):
        if not ytdlp_available(): return []
        cmd = _ytdlp_base() + ["--flat-playlist","--print","%(url)s",
               "--no-warnings","--proxy",self.proxy,"--no-check-certificates",self.profile]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            return list(dict.fromkeys([l.strip() for l in r.stdout.splitlines() if "/sets/" in l]))
        except Exception as e:
            log.warning("list_playlists: %s", e); return []

    def download(self, urls, on_line):
        for url in urls:
            on_line(f"▶ {os.path.basename(url)}")
            cmd = self._cmd([url])
            if not cmd:
                on_line("   ❌ yt-dlp not available"); return
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True, bufsize=1)
                for line in proc.stdout:
                    line = line.rstrip()
                    if line.startswith("[download] Destination:"):
                        on_line(f"   ⬇ {os.path.basename(line.split('Destination:',1)[1].strip())}")
                    elif "[ExtractAudio]" in line: on_line("   🎵 конвертирую…")
                    elif line.startswith("ERROR"): on_line(f"   ❌ {line[:120]}")
                proc.wait(); on_line(f"   ✓ {os.path.basename(url)}")
            except Exception as e: on_line(f"   💥 {e}")

# ═══════════════════ MITM ═══════════════════
import requests

def _read_head(sock, buf):
    while b"\r\n\r\n" not in buf[0]:
        c = sock.recv(65536)
        if not c: return None
        buf[0] += c
    head, _, rest = buf[0].partition(b"\r\n\r\n"); buf[0] = rest
    return head

def _handle_client(client):
    try:
        buf = [b""]; head = _read_head(client, buf)
        if not head: return
        lines = head.decode("latin-1").split("\r\n")
        method, target, _ = lines[0].split(" ", 2)
        if method != "CONNECT":
            client.sendall(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n"); return
        host, port = target.rsplit(":", 1)
        client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(CERT_FILE, KEY_FILE)
        tls = ctx.wrap_socket(client, server_side=True)
        sess = requests.Session(); sess.trust_env = False
        buf = [b""]
        while True:
            head = _read_head(tls, buf)
            if not head: break
            hl = head.decode("latin-1").split("\r\n")
            try: rm, rp, _ = hl[0].split(" ", 2)
            except ValueError: break
            hdrs = {}
            for h in hl[1:]:
                if ": " in h: k, v = h.split(": ", 1); hdrs[k] = v
            cl = int(hdrs.get("Content-Length", 0)); body = buf[0]
            while len(body) < cl:
                c = tls.recv(65536)
                if not c: return
                body += c
            if cl: body, buf[0] = body[:cl], body[cl:]
            else: body = b""
            url = f"https://{host}{rp}"
            wurl = f"https://{WORKER_HOST}/?u={quote(url, safe='')}"
            fwd = {k:v for k,v in hdrs.items() if k.lower() not in ("host","proxy-connection","content-length")}
            try:
                r = sess.request(rm, wurl, headers=fwd, data=body if body else None, stream=False, timeout=180)
            except Exception: break
            resp = f"HTTP/1.1 {r.status_code} {r.reason}\r\n"
            for k, v in r.headers.items():
                if k.lower() in ("transfer-encoding","content-encoding","content-length"): continue
                resp += f"{k}: {v}\r\n"
            data = r.content
            resp += f"Content-Length: {len(data)}\r\n\r\n"
            tls.sendall(resp.encode("latin-1") + data)
            if hdrs.get("Connection","").lower() == "close": break
        try: tls.close()
        except Exception: pass
    except Exception: pass
    finally:
        try: client.close()
        except Exception: pass

def run_proxy():
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((MITM_HOST, MITM_PORT)); s.listen(100)
    while True:
        try:
            c, _ = s.accept()
            threading.Thread(target=_handle_client, args=(c,), daemon=True).start()
        except Exception: break

def gen_cert():
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    sub = iss = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, u"localhost")])
    cert = (x509.CertificateBuilder().subject_name(sub).issuer_name(iss)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(datetime.datetime.utcnow())
            .not_valid_after(datetime.datetime.utcnow()+datetime.timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(u"localhost")]), critical=False)
            .sign(key, hashes.SHA256()))
    os.makedirs(os.path.dirname(CERT_FILE) or ".", exist_ok=True)
    open(CERT_FILE,"wb").write(cert.public_bytes(serialization.Encoding.PEM))
    open(KEY_FILE,"wb").write(key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))

def start_proxy():
    if not (os.path.exists(CERT_FILE) and os.path.exists(KEY_FILE)):
        try: gen_cert()
        except Exception as e:
            log.error("gen_cert: %s", e); return False
    threading.Thread(target=run_proxy, daemon=True).start()
    for _ in range(50):
        try:
            s = socket.create_connection((MITM_HOST, MITM_PORT), timeout=0.2); s.close(); return True
        except Exception: time.sleep(0.1)
    return False

def check_worker():
    try:
        r = requests.get(f"https://{WORKER_HOST}/", timeout=10)
        return "fetch-proxy" in r.text
    except Exception:
        return False

# ═══════════════════ TUI WIDGETS ═══════════════════
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import (Header, Footer, Static, ListView, ListItem, Label,
                             DataTable, ProgressBar, Input, Button, Select)
from textual.screen import ModalScreen
from textual.message import Message
from rich.text import Text
from PIL import Image
import numpy as np

class TrackList(DataTable):
    class HL(Message):
        def __init__(self, i): super().__init__(); self.idx = i
    class Sel(Message):
        def __init__(self, i): super().__init__(); self.idx = i
    def on_data_table_row_highlighted(self, e): self.post_message(self.HL(e.cursor_row))
    def on_data_table_row_selected(self, e): self.post_message(self.Sel(e.cursor_row))

# ═══════════════════ SCREENS ═══════════════════
class SettingsScreen(ModalScreen):
    def __init__(self, app):
        super().__init__(); self.a = app
        self.lang = app.lang; self.themes = list(load_themes().keys())

    def compose(self):
        s = self.a.store
        with VerticalScroll(id="settings"):
            yield Label(f"⚙ {_('settings', self.lang)}", classes="panel-title")
            yield Label(_("lang", self.lang))
            yield Select([("Русский","ru"),("English","en")], value=self.lang,
                        allow_blank=False, id="sel_lang")
            yield Label(_("theme", self.lang))
            yield Select([(t,t) for t in self.themes],
                        value=s.get("theme","dracula"), allow_blank=False, id="sel_theme")
            yield Label(_("cover_qual", self.lang))
            yield Select([(f"{q}%",q) for q in (40,60,80,100)],
                        value=s.get("cover_quality",80), allow_blank=False, id="sel_quality")
            yield Label(_("placeholder", self.lang))
            yield Select([(_("off",self.lang),"off"),(_("on",self.lang),"on")],
                        value="on" if s.get("placeholder", False) else "off",
                        allow_blank=False, id="sel_ph")
            yield Label(_("vol", self.lang))
            yield Select([(f"{v}%",v) for v in (20,40,60,80,100)],
                        value=int(s.get("volume",1.0)*100), allow_blank=False, id="sel_vol")
            yield Label(_("speed", self.lang))
            yield Select([(f"{v}x",v) for v in (0.5,0.75,1.0,1.25,1.5,2.0)],
                        value=s.get("speed",1.0), allow_blank=False, id="sel_speed")
            yield Label(_("rep", self.lang))
            yield Select([(_("off",self.lang),"off"),(_("one",self.lang),"one"),(_("all",self.lang),"all")],
                        value=s.get("repeat","off"), allow_blank=False, id="sel_repeat")
            yield Label(_("vis", self.lang))
            yield Select([(_("off",self.lang),"off"),(_("on",self.lang),"on")],
                        value="on" if s.get("visualizer",True) else "off",
                        allow_blank=False, id="sel_vis")
            yield Button(_("save", self.lang), id="save", variant="primary")
            yield Button(_("close", self.lang), id="close")

    def on_button_pressed(self, ev):
        if ev.button.id == "close": self.dismiss(); return
        if ev.button.id == "save":
            s = self.a.store
            s.set("language", self.query_one("#sel_lang", Select).value)
            s.set("theme", self.query_one("#sel_theme", Select).value)
            s.set("cover_quality", self.query_one("#sel_quality", Select).value)
            s.set("placeholder", self.query_one("#sel_ph", Select).value == "on")
            s.set("volume", self.query_one("#sel_vol", Select).value/100)
            s.set("speed", self.query_one("#sel_speed", Select).value)
            s.set("repeat", self.query_one("#sel_repeat", Select).value)
            s.set("visualizer", self.query_one("#sel_vis", Select).value == "on")
            self.a.apply_settings()
            self.dismiss()

class HelpScreen(ModalScreen):
    def compose(self):
        with VerticalScroll():
            yield Static(HELP_TEXT, id="helptext")
            yield Button("OK", id="close")
    def on_button_pressed(self, ev): self.dismiss()

class FirstRunScreen(ModalScreen):
    def __init__(self):
        super().__init__(); self.lang = "ru"
    def compose(self):
        yield Label(_("welcome", self.lang), classes="panel-title")
        yield Label(_("lang", self.lang))
        yield Select([("Русский","ru"),("English","en")], value="ru",
                    allow_blank=False, id="lang")
        yield Label(_("prof", self.lang))
        yield Input(value=CONFIG["profile_url"], id="prof")
        yield Button(_("start", self.lang), id="start", variant="primary")
    def on_button_pressed(self, ev):
        if ev.button.id == "start":
            self.dismiss({"lang": self.query_one("#lang", Select).value,
                          "profile": self.query_one("#prof", Input).value.strip()})

class InputScreen(ModalScreen):
    def __init__(self, prompt): super().__init__(); self.prompt = prompt
    def compose(self):
        yield Label(self.prompt)
        yield Input(id="input")
        with Horizontal():
            yield Button("OK", id="ok", variant="primary")
            yield Button("Cancel", id="cancel")
    def on_mount(self): self.query_one("#input", Input).focus()
    def on_button_pressed(self, ev):
        if ev.button.id == "ok": self.dismiss(self.query_one("#input", Input).value)
        else: self.dismiss(None)
    def on_input_submitted(self, ev): self.dismiss(ev.value)

HELP_TEXT = f"""[b]PIPI v{VERSION} — горячие клавиши[/b]

[b]Навигация[/b]
  ↑↓            перемещение
  Tab           между панелями
  Enter         играть / открыть
  Esc           назад

[b]Воспроизведение[/b]
  Space         пауза/продолжить
  N / P         следующий / предыдущий
  , / .         -5с / +5с
  + / -         громкость
  V             3D-спин

[b]Библиотека[/b]
  F             избранное ★
  Q             в очередь
  Ctrl+Q/H/T    очередь / недавно / топ

[b]Своё[/b]
  C             своя обложка (путь)
  Ctrl+N        новый плейлист
  Ctrl+A/D      добавить/удалить из плейлиста

[b]Поиск[/b]
  /             фильтр в списке
  Ctrl+F        глобальный поиск
  Ctrl+S        сортировка

[b]Прочее[/b]
  S             настройки (тема, качество, язык)
  F11           полный экран
  D/E/W/R       скачать/m3u/watch/rescan
  ?             эта справка
  Ctrl+C        выход
"""

# ═══════════════════ MAIN APP ═══════════════════
class PipiApp(App):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.lang = store.get("language", "ru")
        self.player = Player(store)
        self.downloader = Downloader(store)
        self.spectrum = Spectrum()
        self.current_playlist = None
        self.current_paths: list[str] = []
        self._displayed_paths: list[str] = []
        self.current_idx = -1
        self._downloading = False
        self._sort_mode = "name"
        self._search_query = ""
        self._queue: list[str] = []
        self._fullscreen = False
        self._preview_timer = None
        self._preview_active = False
        self._last_progress_val = -1
        self._last_status_text = ""

    def _q(self, key): return _(key, self.lang)

    def compose(self):
        yield Header(show_clock=True)
        with Horizontal():
            with Vertical(id="left"):
                yield Label(f"📂 {self._q('pl')}", classes="panel-title")
                yield ListView(id="playlists")
            with Vertical(id="center"):
                yield Label(f"🎵 {self._q('tr')}", classes="panel-title")
                yield TrackList(id="tracks", cursor_type="row", zebra_stripes=True)
            with VerticalScroll(id="right"):
                yield Static("", id="cover")
                yield Static("", id="spectrum")
                yield Static("", id="info")
                yield Static("", id="desc")
        with Horizontal(id="player-bar"):
            yield Static("⏹ STOPPED", id="status")
            yield ProgressBar(total=100, show_eta=False, id="progress")
            yield Static("🔊", id="vol")

    BINDINGS = [
        Binding("space","toggle_play","Play/Pause"),
        Binding("n","next_track","Next"),
        Binding("p","prev_track","Prev"),
        Binding("enter","play_selected","Play"),
        Binding("comma","seek_back","-5s"),
        Binding("period","seek_fwd","+5s"),
        Binding("f","toggle_fav","★ Fav"),
        Binding("q","add_queue","Queue"),
        Binding("c","custom_cover","Cover"),
        Binding("ctrl+q","show_queue","Show Q"),
        Binding("ctrl+h","show_recent","Recent"),
        Binding("ctrl+t","show_top","Top"),
        Binding("ctrl+n","new_playlist","New PL"),
        Binding("ctrl+a","add_to_playlist","Add to PL"),
        Binding("ctrl+d","del_from_playlist","Del from PL"),
        Binding("ctrl+f","global_search","Search"),
        Binding("ctrl+s","cycle_sort","Sort"),
        Binding("slash","local_search","Filter"),
        Binding("s","open_settings","Settings"),
        Binding("v","toggle_spin","Spin"),
        Binding("f11","toggle_fullscreen","Fullscreen"),
        Binding("d","download_all","Download"),
        Binding("e","export_m3u","M3U"),
        Binding("w","toggle_watch","Watch"),
        Binding("r","rescan","Rescan"),
        Binding("question_mark","open_help","Help"),
        Binding("plus,equal","vol_up","+Vol"),
        Binding("minus","vol_down","-Vol"),
        Binding("tab","focus_next","Next panel",show=False),
        Binding("shift+tab","focus_prev","Prev panel",show=False),
        Binding("escape","focus_playlists","Back",show=False),
        Binding("ctrl+c","quit","Quit"),
    ]

    CSS = theme_css("dracula") + """
    #left{width:26%} #center{width:40%} #right{width:34%}
    #cover{height:22;content-align:center middle}
    #spectrum{height:9;content-align:center middle}
    #info{height:auto;padding:1 0} #desc{height:auto}
    #player-bar{height:3} #status{width:30%} #progress{width:55%} #vol{width:15%;text-align:right}
    .panel-title{text-style:bold}
    """

    def on_mount(self):
        global _show_placeholder
        _show_placeholder = self.store.get("placeholder", False)
        self.title = f"PIPI v{VERSION}"
        self.sub_title = f"via {WORKER_HOST}"
        self.cover = CoverRenderer(42, 20, self.store.get("cover_quality",80))
        if self.store.get("spin_enabled", True):
            self.cover.start_spin(self.store.get("spin_speed", 45))
        self._build_playlist_list()
        self._update_vol()
        self.set_interval(0.5, self._tick)
        self.set_interval(1/18, self._cover_tick)

    def apply_settings(self):
        global _show_placeholder
        self.lang = self.store.get("language","ru")
        _show_placeholder = self.store.get("placeholder", False)
        q = self.store.get("cover_quality", 80)
        self.cover.set_quality(q)
        self.stylesheet = theme_css(self.store.get("theme","dracula"))
        self.player.volume(self.store.get("volume",1.0))
        self.player.speed(self.store.get("speed",1.0))
        self.player.repeat(self.store.get("repeat","off"))
        self._update_vol()

    def _build_playlist_list(self):
        lv = self.query_one("#playlists", ListView)
        lv.clear()
        n_fav = len(self.store.favs())
        items = [
            ("__fav__",  f"⭐ {self._q('fav')} ({n_fav})"),
            ("__queue__",f"▶ {self._q('q')} ({len(self._queue)})"),
            ("__recent__",f"🕐 {self._q('rec')}"),
            ("__top__",   f"🔥 {self._q('top')}"),
            ("__smart__", f"✨ {self._q('smart')}"),
        ]
        for k, label in items:
            it = ListItem(Label(label)); it.data = (k, "", 0); lv.append(it)
        for name in self.store.my_playlists():
            it = ListItem(Label(f"📁 {name}"))
            it.data = ("__mypl__:"+name, "", 0); lv.append(it)
        for name in sorted(os.listdir(ROOT_DIR)):
            p = os.path.join(ROOT_DIR, name)
            if os.path.isdir(p) and not name.startswith("."):
                n = sum(1 for f in os.listdir(p) if is_audio(f))
                if n > 0:
                    it = ListItem(Label(f"{name} ({n})"))
                    it.data = (name, p, n); lv.append(it)
        if lv.children:
            lv.index = 0; lv.focus()

    def on_list_view_highlighted(self, ev):
        if not ev.item or not hasattr(ev.item, "data"): return
        key, path, _ = ev.item.data
        self._preview_active = True
        if self._preview_timer:
            try: self._preview_timer.stop()
            except Exception: pass
        self._preview_timer = self.set_timer(0.15, lambda k=key,p=path: self._render_preview(k,p))

    def _render_preview(self, key, path):
        if not self._preview_active: return
        if key == "__fav__": paths = self.store.favs(); title = f"⭐ {self._q('fav')}"
        elif key == "__queue__": paths = list(self._queue); title = f"▶ {self._q('q')}"
        elif key == "__recent__": paths = self.store.recent(200); title = f"🕐 {self._q('rec')}"
        elif key == "__top__": paths = self.store.top(200); title = f"🔥 {self._q('top')}"
        elif key == "__smart__":
            all_p = self.store.all_paths()
            paths = [p for p in all_p if not self.store.plays(p)][:100]
            title = f"✨ {self._q('smart')}"
        elif key.startswith("__mypl__:"):
            name = key.split(":",1)[1]
            paths = [p for p in self.store.get_mypl(name) if os.path.exists(p)]
            title = f"📁 {name}"
        elif os.path.isdir(path):
            paths = [os.path.join(path,f) for f in sorted(os.listdir(path)) if is_audio(f)]
            title = os.path.basename(path)
        else: paths = []; title = key

        lines = [f"[bold]{title}[/bold]  [dim]({len(paths)} трек.)[/dim]\n"]
        for i, p in enumerate(paths[:10]):
            m = self.store.track_meta(p)
            t = (m[0] if m else os.path.basename(p)) or "?"
            lines.append(f"  {i+1:2d}. {t[:38]}")
        if len(paths) > 10:
            lines.append(f"  [dim]… ещё {len(paths)-10}[/dim]")
        if paths:
            tot = sum((self.store.track_meta(p) or (0,0,0))[2] or 0 for p in paths)
            h = int(tot//3600); m_ = int((tot%3600)//60)
            lines.append(f"\n[dim]Всего: {'%dч %dм'%(h,m_) if h else fmt_dur(tot)}[/dim]")
        self.query_one("#info", Static).update(Text.from_markup("\n".join(lines)))
        self.query_one("#desc", Static).update("")
        if paths:
            try: self.query_one("#cover", Static).update(self.cover.render(paths[0], 0))
            except Exception: self.query_one("#cover", Static).update("")
        else:
            self.query_one("#cover", Static).update("")

    def on_list_view_selected(self, ev):
        if not ev.item or not hasattr(ev.item, "data"): return
        key, path, _ = ev.item.data
        self.current_playlist = (key, path)
        self._load_playlist(key, path)

    def _load_playlist(self, key, path):
        if key == "__fav__": paths = self.store.favs()
        elif key == "__queue__": paths = list(self._queue)
        elif key == "__recent__": paths = self.store.recent(200)
        elif key == "__top__": paths = self.store.top(200)
        elif key == "__smart__":
            all_p = self.store.all_paths()
            paths = [p for p in all_p if not self.store.plays(p)][:100]
        elif key.startswith("__mypl__:"):
            paths = [p for p in self.store.get_mypl(key.split(":",1)[1]) if os.path.exists(p)]
        else:
            paths = [os.path.join(path,f) for f in sorted(os.listdir(path)) if is_audio(f)] if os.path.isdir(path) else []
        self.current_paths = paths
        self._populate_tracks()

    def _populate_tracks(self):
        paths = self.current_paths
        if self._search_query:
            q = self._search_query.lower()
            paths = [p for p in paths if q in os.path.basename(p).lower()
                     or q in ((self.store.track_meta(p) or ("",""))[1] or "").lower()]
        if self._sort_mode == "name":
            paths = sorted(paths, key=lambda p: os.path.basename(p).lower())
        elif self._sort_mode == "artist":
            paths = sorted(paths, key=lambda p: ((self.store.track_meta(p) or ("","",""))[1] or "", os.path.basename(p).lower()))
        elif self._sort_mode == "duration":
            paths = sorted(paths, key=lambda p: -((self.store.track_meta(p) or (0,0,0))[2] or 0))
        elif self._sort_mode == "date":
            paths = sorted(paths, key=lambda p: -os.path.getmtime(p))

        self._displayed_paths = paths
        tbl = self.query_one("#tracks", TrackList)
        tbl.clear(columns=True)
        tbl.add_columns("★","#","Название","Артист","Время")
        for i, p in enumerate(paths):
            m = self.store.track_meta(p)
            title = (m[0] if m else os.path.basename(p)) or "?"
            artist = (m[1] if m else "") or "—"
            dur = (m[2] if m else 0) or 0
            star = "★" if self.store.is_fav(p) else "·"
            tbl.add_row(star, str(i+1), title[:55], artist[:25], fmt_dur(dur), key=str(i))
        if paths:
            tbl.move_cursor(row=0); self._show_track(0)
        tbl.focus()

    def on_track_list_hl(self, msg): self._show_track(msg.idx)
    def on_track_list_sel(self, msg): self._play_index(msg.idx)

    def _show_track(self, idx):
        self._preview_active = False
        if self._preview_timer:
            try: self._preview_timer.stop()
            except Exception: pass
        self.current_idx = idx
        cover_w = self.query_one("#cover", Static)
        info = self.query_one("#info", Static)
        desc = self.query_one("#desc", Static)
        if idx < 0 or idx >= len(self._displayed_paths):
            cover_w.update(""); info.update(""); desc.update(""); return
        p = self._displayed_paths[idx]
        t = load_track_cached(p)
        cover_w.update(self.cover.render(p, 0 if not self.cover.is_spinning() else self.cover.current_angle()))
        star = "★ " if self.store.is_fav(p) else ""
        plays = self.store.plays(p)
        info.update(f"[bold]{star}{t.title}[/bold]\n[cyan]{t.artist or '—'}[/cyan]\n"
                    f"[dim]{fmt_dur(t.duration)} · ▶{plays}[/dim]")
        desc.update(Text(t.description[:1500] if t.description else self._q("ndesc"),
                         style="dim italic"))

    def _cover_tick(self):
        if not self.cover.is_spinning(): return
        if not (0 <= self.current_idx < len(self._displayed_paths)): return
        p = self._displayed_paths[self.current_idx]
        try: self.query_one("#cover", Static).update(self.cover.render(p, self.cover.current_angle()))
        except Exception: pass

    def _play_index(self, idx):
        if 0 <= idx < len(self._displayed_paths):
            p = self._displayed_paths[idx]
            t = load_track_cached(p)
            self._show_track(idx)
            if self.player.play(p, t.duration):
                self.query_one("#tracks", TrackList).move_cursor(row=idx)
                self._update_status()

    def action_play_selected(self): self._play_index(self.current_idx)
    def action_toggle_play(self):
        if self.player.state == "stopped": self._play_index(self.current_idx)
        else: self.player.toggle_pause(); self._update_status()
    def action_next_track(self):
        if self.current_idx+1 < len(self._displayed_paths): self._play_index(self.current_idx+1)
    def action_prev_track(self):
        if self.current_idx-1 >= 0: self._play_index(self.current_idx-1)
    def action_seek_back(self): self.player.seek_rel(-SEEK_STEP)
    def action_seek_fwd(self): self.player.seek_rel(SEEK_STEP)

    def action_vol_up(self): self.player.volume(min(1.0, self.player.volume()+0.05)); self._update_vol()
    def action_vol_down(self): self.player.volume(max(0.0, self.player.volume()-0.05)); self._update_vol()
    def _update_vol(self): self.query_one("#vol", Static).update(f"🔊 {int(self.player.volume()*100)}%")
    def _update_status(self):
        s = self.player.state.upper()
        icon = {"PLAYING":"▶","PAUSED":"⏸","STOPPED":"⏹"}.get(s,"⏹")
        self.query_one("#status", Static).update(f"{icon} {s}")

    def _tick(self):
        if self.player.is_finished():
            self.player.stop()
            if self.player.repeat() == "one":
                self._play_index(self.current_idx)
            elif self.current_idx + 1 < len(self._displayed_paths):
                self._play_index(self.current_idx + 1)
            elif self.player.repeat() == "all" and self._displayed_paths:
                self._play_index(0)
            else:
                self._update_status()
            return
        if self.player.path and self.player.duration > 0:
            pos = int(self.player.position()); dur = self.player.duration
            if pos != self._last_progress_val:
                self.query_one("#progress", ProgressBar).update(total=max(dur,1), progress=pos)
                icon = "▶" if self.player.state == "playing" else "⏸"
                new_txt = f"{icon} {fmt_dur(pos)}/{fmt_dur(dur)}"
                if new_txt != self._last_status_text:
                    self.query_one("#status", Static).update(new_txt)
                    self._last_status_text = new_txt
                self._last_progress_val = pos
            if self.store.get("visualizer", True) and self.player.state == "playing":
                spec = self.spectrum.bars_at(self.player.path, self.player.position())
                if spec: self.query_one("#spectrum", Static).update(spec)

    def action_toggle_fav(self):
        if 0 <= self.current_idx < len(self._displayed_paths):
            p = self._displayed_paths[self.current_idx]
            new = self.store.toggle_fav(p)
            self.notify(f"{'★ +' if new else '☆ -'} {os.path.basename(p)}")
            self._build_playlist_list(); self._populate_tracks()

    def action_add_queue(self):
        if 0 <= self.current_idx < len(self._displayed_paths):
            p = self._displayed_paths[self.current_idx]
            self._queue.append(p); self.notify("▶ queued")

    def action_custom_cover(self):
        if not (0 <= self.current_idx < len(self._displayed_paths)):
            self.notify(self._q("pick_track"), severity="warning"); return
        p = self._displayed_paths[self.current_idx]
        def cb(image_path):
            if image_path is None: return
            ok = set_custom_cover(p, image_path.strip())
            if ok:
                self.cover.invalidate_path(p)
                self._show_track(self.current_idx)
                self.notify(self._q("cover_set") if image_path.strip() else self._q("cover_removed"))
            else:
                self.notify(self._q("cover_bad"), severity="error")
        self.push_screen(InputScreen(self._q("custom_cover")), cb)

    def action_show_queue(self): self._load_playlist("__queue__", "")
    def action_show_recent(self): self._load_playlist("__recent__", "")
    def action_show_top(self): self._load_playlist("__top__", "")

    def action_new_playlist(self):
        def cb(name):
            if name and name.strip():
                self.store.save_mypl(name.strip(), [])
                self._build_playlist_list()
        self.push_screen(InputScreen(f"{self._q('mypl')}:"), cb)

    def action_add_to_playlist(self):
        if not (0 <= self.current_idx < len(self._displayed_paths)): return
        if not self.current_playlist or not self.current_playlist[0].startswith("__mypl__:"):
            self.notify("Открой свой плейлист (Ctrl+N)", severity="warning"); return
        name = self.current_playlist[0].split(":",1)[1]
        p = self._displayed_paths[self.current_idx]
        tracks = self.store.get_mypl(name)
        if p not in tracks: tracks.append(p); self.store.save_mypl(name, tracks)

    def action_del_from_playlist(self):
        if not (0 <= self.current_idx < len(self._displayed_paths)): return
        if not self.current_playlist or not self.current_playlist[0].startswith("__mypl__:"): return
        name = self.current_playlist[0].split(":",1)[1]
        p = self._displayed_paths[self.current_idx]
        tracks = [t for t in self.store.get_mypl(name) if t != p]
        self.store.save_mypl(name, tracks)
        self._load_playlist(self.current_playlist[0], "")

    def action_local_search(self):
        def cb(q):
            self._search_query = (q or "").strip(); self._populate_tracks()
        self.push_screen(InputScreen("Filter:"), cb)

    def action_global_search(self):
        def cb(q):
            if q and q.strip():
                paths = self.store.search(q.strip())
                self.current_paths = paths; self._search_query = ""
                self._populate_tracks()
        self.push_screen(InputScreen(self._q("search") + ":"), cb)

    def action_cycle_sort(self):
        modes = ["name","artist","date","duration"]
        self._sort_mode = modes[(modes.index(self._sort_mode)+1) % 4]
        self.notify(f"Sort: {self._sort_mode}")
        self._populate_tracks()

    def action_focus_next(self):
        pl = self.query_one("#playlists", ListView)
        tbl = self.query_one("#tracks", TrackList)
        (tbl if self.focused is pl else pl).focus()
    def action_focus_prev(self):
        pl = self.query_one("#playlists", ListView)
        tbl = self.query_one("#tracks", TrackList)
        (pl if self.focused is tbl else tbl).focus()
    def action_focus_playlists(self): self.query_one("#playlists", ListView).focus()

    def action_toggle_spin(self):
        if self.cover.is_spinning():
            self.cover.stop_spin(); self.store.set("spin_enabled", False)
        else:
            self.cover.start_spin(self.store.get("spin_speed", 45))
            self.store.set("spin_enabled", True)

    def action_toggle_fullscreen(self):
        self._fullscreen = not self._fullscreen
        for w in ("#left","#center"):
            self.query_one(w).styles.display = "none" if self._fullscreen else "block"
        self.query_one("#right").styles.width = "100%" if self._fullscreen else "34%"

    def action_open_settings(self): self.push_screen(SettingsScreen(self))
    def action_open_help(self): self.push_screen(HelpScreen())

    def action_download_all(self):
        if self._downloading: return
        if not ytdlp_available():
            self.notify(self._q("no_ytdlp"), severity="warning"); return
        self._downloading = True
        def worker():
            urls = self.downloader.list_playlists()
            if not urls:
                self.notify("No playlists (Worker down?)", severity="error")
                self._downloading = False; return
            self.downloader.download(urls, lambda m: self.notify(m[:60]))
            self.call_from_thread(self._build_playlist_list)
            self._downloading = False
        threading.Thread(target=worker, daemon=True).start()

    def action_export_m3u(self):
        if not self.current_playlist or not self.current_playlist[1]: return
        p = self.current_playlist[1]
        files = [f for f in sorted(os.listdir(p)) if is_audio(f)]
        if not files: return
        m3u = os.path.join(p, os.path.basename(p)+".m3u")
        with open(m3u,"w",encoding="utf-8") as f:
            f.write("#EXTM3U\n")
            for fn in files: f.write(fn+"\n")
        self.notify(f"💾 {m3u}")

    def action_toggle_watch(self):
        self.notify("Watch-mode: запусти D вручную или через Task Scheduler")

    def action_rescan(self):
        self.cover.invalidate_path("")
        self.store._refresh_meta()
        self._build_playlist_list()

# ═══════════════════ ENTRY ═══════════════════
def _ensure_dirs():
    for d in (ROOT_DIR, COVERS_DIR, THEMES_DIR):
        try: os.makedirs(d, exist_ok=True)
        except Exception as e: log.error("mkdir %s: %s", d, e)

def main():
    _ensure_dirs()
    log.info("PIPI v%s | config=%s | root=%s | frozen=%s",
             VERSION, CONFIG_FILE, ROOT_DIR, getattr(sys, "frozen", False))
    log.info("yt-dlp: %s (%s)", YTDLP_MODE, YTDLP_EXE or "default")
    ff = ffmpeg_bin()
    log.info("ffmpeg: %s", ff if ff else "NOT FOUND")

    store = Store(DB_FILE)

    if not store.get("first_run_done", False):
        result_holder = {}
        def on_first(result):
            if result:
                result_holder.update(result)
                store.set("language", result["lang"])
                store.set("profile_url", result["profile"])
            store.set("first_run_done", True)
        class WizardApp(App):
            def on_mount(self):
                self.push_screen(FirstRunScreen(), on_first)
                self.set_timer(120, self.exit)
        try: WizardApp().run()
        except Exception as e: log.warning("wizard: %s", e)

    auto_update_ytdlp()

    if not check_worker():
        log.warning("Worker %s not responding — download may not work", WORKER_HOST)

    if not start_proxy():
        log.warning("Cannot bind proxy on %s:%s — download will be disabled", MITM_HOST, MITM_PORT)

    try:
        PipiApp(store).run()
    finally:
        store.close()

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        log.exception("fatal: %s", e)
        raise