"""Moteur du Telechargeur : sources (YouTube, SoundCloud, Spotify, Apple Music,
Instagram, TikTok...), conversion locale, reglages.

Le telechargement passe par bin/yt-dlp(.exe) (mis a jour automatiquement a chaque
lancement), dans un sous-processus : une erreur ne peut pas planter l'interface.
"""
import json
import os
import re
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
from pathlib import Path

APP_VERSION = "2.2"
WIN = os.name == "nt"
MAC = sys.platform == "darwin"
EXE = ".exe" if WIN else ""
FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable).parent if FROZEN else Path(__file__).resolve().parent
if WIN:
    DATA = Path(os.environ.get("APPDATA", Path.home())) / "Telechargeur"
elif MAC:
    DATA = Path.home() / "Library" / "Application Support" / "Telechargeur"
else:
    DATA = Path.home() / ".telechargeur"
DATA.mkdir(parents=True, exist_ok=True)
# Mac : les outils sont dans Telechargeur.app/Contents/Resources/bin
BIN = APP_DIR.parent / "Resources" / "bin" if (MAC and FROZEN) else APP_DIR / "bin"
DENO = BIN / ("deno" + EXE)
YTDLP = BIN / ("yt-dlp" + EXE)
if MAC and FROZEN:
    # l'app peut etre en lecture seule (/Applications) : yt-dlp est copie dans un dossier
    # ou il peut se mettre a jour tout seul
    _own = DATA / "bin" / "yt-dlp"
    try:
        if not _own.exists() and YTDLP.exists():
            import shutil
            _own.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(YTDLP, _own)
            _own.chmod(0o755)
        if _own.exists():
            YTDLP = _own
    except OSError:
        pass
    try:  # enleve la "quarantaine" macOS de l'app (sinon chaque outil interne est bloque)
        subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(APP_DIR.parent.parent)],
                       capture_output=True, timeout=30)
    except Exception:
        pass
CONFIG = DATA / "config.json"
LOG_FILE = DATA / "dernier_telechargement.log"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


BROWSERS = ["firefox", "edge", "chrome", "brave", "opera"] + (["safari"] if MAC else [])
# libelle affiche -> reglage moteur (le premier de chaque liste est le choix par defaut)
QUALITIES = {
    "wav": {
        "Original - 24 bits (recommande)": "-c:a pcm_s24le",
        "Original - 32 bits flottant": "-c:a pcm_f32le",
        "Qualite CD - 16 bits / 44,1 kHz": "-c:a pcm_s16le -ar 44100",
        "16 bits / 48 kHz": "-c:a pcm_s16le -ar 48000",
    },
    "mp3": {
        "320 kb/s (maximum)": "320K",
        "256 kb/s": "256K",
        "192 kb/s": "192K",
        "128 kb/s": "128K",
    },
    "mp4": {
        "Maximum disponible (jusqu'a 8K)": "",
        "4K (2160p)": "res:2160",
        "1440p": "res:1440",
        "1080p": "res:1080",
        "720p": "res:720",
        "480p": "res:480",
        "360p": "res:360",
        "1080p compatible partout (H.264/AAC)": "res:1080,vcodec:h264,acodec:aac",
        "Maximum compatible partout (H.264/AAC)": "vcodec:h264,res,acodec:aac",
    },
}
APP_ID = "prodbysotam.Telechargeur"
AUTH_RE =re.compile(r"login|log in|sign in|cookies|private|rate.?limit|confirm you.?re not|confirm your age|\bage\b|age.restrict|not a bot|empty media|requested content is not available", re.I)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


# ---------------------------------------------------------------- outils
def load_config():
    for p in (CONFIG, APP_DIR / "config.json"):  # 2e = ancien emplacement
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_config(cfg):
    try:
        CONFIG.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except Exception:
        pass


def find_ffmpeg():
    if (BIN / ("ffmpeg" + EXE)).exists():
        return str(BIN)
    from shutil import which
    p = which("ffmpeg")
    return str(Path(p).parent) if p else None


def downloads_dir():
    """Le vrai dossier Telechargements de Windows (meme s'il a ete deplace)."""
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]
        g = GUID(0x374DE290, 0x123F, 0x4565, (ctypes.c_ubyte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B))
        p = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0:
            return p.value
    except Exception:
        pass
    return str(Path.home() / "Downloads")


VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".wmv", ".mpg", ".mpeg", ".3gp", ".ts",
             ".m4a", ".aac", ".opus", ".ogg", ".flac", ".wav", ".mp3", ".wma", ".aiff", ".aif"}


def unique_path(p):
    p, n = Path(p), 2
    out = p
    while out.exists():
        out = p.with_name(f"{p.stem} ({n}){p.suffix}")
        n += 1
    return out


def safe_name(s):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", s).strip(" .")
    return s[:180] or "piste"


def env():
    e = dict(os.environ)
    e["PYTHONUTF8"] = "1"
    e["PYTHONIOENCODING"] = "utf-8"
    e["PATH"] = os.pathsep.join([str(BIN), e.get("PATH", "")])
    return e


def soundcloud_meta(url):
    """(artiste, titre, complet) d'un son SoundCloud, meme protege (DRM).
    complet = False si SoundCloud ne donne rien ou seulement l'extrait de 30 s."""
    try:
        r = subprocess.run([str(YTDLP), "--ignore-config", "--encoding", "utf-8", "--ignore-no-formats-error",
                            "--skip-download", "--no-playlist", "--print", "%(artist,uploader)s\t%(track,title)s\t%(formats.:.format_id)s", "--", url],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env(),
                           creationflags=NO_WINDOW, timeout=60)
        line = [l for l in r.stdout.splitlines() if "\t" in l][-1]
        artist, title, fmts = line.split("\t", 2)
        full = any("preview" not in f for f in re.findall(r"'([^']+)'", fmts))
        return (artist.strip(), title.strip(), full) if title.strip() and title != "NA" else None
    except (OSError, IndexError, subprocess.SubprocessError):
        return None


# ---------------------------------------------------------------- Spotify
def spotify_tracks(url):
    """Lit titre/artistes depuis la page publique 'embed' de Spotify.
    Renvoie (nom_du_dossier_ou_None, [(artiste, titre), ...])."""
    m = re.search(r"open\.spotify\.com/(?:intl-[a-z]+/)?(?:embed/)?(track|album|playlist|episode)/([A-Za-z0-9]+)", url)
    if not m:
        raise RuntimeError("Lien Spotify non reconnu (il faut un lien de titre, d'album ou de playlist).")
    kind, sid = m.groups()
    req = urllib.request.Request(f"https://open.spotify.com/embed/{kind}/{sid}", headers={"User-Agent": UA})
    html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    data = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not data:
        raise RuntimeError("Spotify n'a pas renvoye les infos du lien.")
    ent = json.loads(data.group(1))["props"]["pageProps"]["state"]["data"]["entity"]
    if kind in ("track", "episode"):
        artists = ", ".join(a.get("name", "") for a in ent.get("artists") or []) or ent.get("subtitle", "")
        return None, [(artists, ent.get("name") or ent.get("title"))]
    tracks = []
    for t in ent.get("trackList") or []:
        artists = (t.get("subtitle") or "").replace(" ", " ")
        tracks.append((artists, t.get("title")))
    return safe_name(ent.get("name") or ent.get("title") or "Spotify"), tracks


# ---------------------------------------------------------------- Apple Music
def http_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "fr-FR,fr;q=0.9"})
    return urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")


def itunes_lookup(ids, country, entity=None):
    q = f"https://itunes.apple.com/lookup?id={ids}&country={country}" + (f"&entity={entity}&limit=500" if entity else "")
    return json.loads(http_get(q)).get("results", [])


def apple_tracks(url):
    """Titre / album / playlist Apple Music -> (nom_du_dossier_ou_None, [(artiste, titre), ...])."""
    m = re.search(r"music\.apple\.com/([a-z]{2})/(album|playlist|song|music-video)/(?:[^/?#]*/)?([^/?#]+)", url)
    if not m:
        raise RuntimeError("Lien Apple Music non reconnu (il faut un lien de titre, d'album ou de playlist).")
    country, kind, pid = m.groups()
    one = re.search(r"[?&]i=(\d+)", url)
    if kind in ("song", "music-video") or one:  # un seul titre
        tid = one.group(1) if one else pid
        r = [x for x in itunes_lookup(tid, country) if x.get("trackName")]
        if not r:
            raise RuntimeError("Apple Music n'a pas renvoye les infos de ce titre.")
        return None, [(r[0]["artistName"], r[0]["trackName"])]
    html = http_get(url.split("?")[0])
    title = re.search(r"<title>(.*?)</title>", html, re.S)
    folder = safe_name(re.split(r"\s[–-]\s", title.group(1).replace("‎", ""))[0]) if title else "Apple Music"
    tracks, seen = [], set()
    data = re.search(r'id="serialized-server-data">(.*?)</script>', html, re.S)
    if data:
        for page in json.loads(data.group(1)).get("data", []):
            for sec in (page.get("data") or {}).get("sections", []):
                for it in sec.get("items") or []:
                    cd = it.get("contentDescriptor") or {} if isinstance(it, dict) else {}
                    if cd.get("kind") == "song" and it.get("title") and it.get("id") not in seen:
                        seen.add(it.get("id"))
                        tracks.append((it.get("artistName") or "", it["title"]))
    if not tracks and kind == "album":  # secours : API publique d'Apple
        tracks = [(x["artistName"], x["trackName"]) for x in itunes_lookup(pid, country, "song") if x.get("trackName")]
    if not tracks:
        raise RuntimeError("Aucun titre trouve sur ce lien Apple Music.")
    return folder, tracks


# ---------------------------------------------------------------- moteur
class Engine:
    def __init__(self, out, log, progress, status, item=lambda name: None):
        self.log, self.progress, self.status, self.item = log, progress, status, item
        self.files = []  # fichiers termines pendant la tache en cours
        self.ready = threading.Event()
        self.stop = threading.Event()
        self.proc = None

    def update(self):
        self.status("Mise a jour du moteur...")
        try:
            subprocess.run([str(YTDLP), "--update-to", "nightly"],
                           capture_output=True, timeout=180, creationflags=NO_WINDOW, env=env())
        except Exception:
            pass  # hors-ligne : on garde la version installee
        self.ready.set()
        self.status("Pret")

    quality = None  # libelle choisi dans l'interface

    def base_args(self, fmt):
        quality = self.quality
        a = [str(YTDLP), "--newline", "--no-colors", "--ignore-config", "--encoding", "utf-8",
             "--retries", "15", "--fragment-retries", "15", "--extractor-retries", "5",
             "--file-access-retries", "10", "--concurrent-fragments", "4",
             "--windows-filenames", "--no-mtime", "--no-playlist", "--embed-metadata", "--no-overwrites",
             "--progress-template", "download:@@ %(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
             "--print", "after_move:@@FILE %(filepath)s"]
        ff = find_ffmpeg()
        if ff:
            a += ["--ffmpeg-location", ff]
        if DENO.exists():
            a += ["--js-runtimes", f"deno:{DENO}"]
        q = QUALITIES[fmt].get(quality) or next(iter(QUALITIES[fmt].values()))
        if fmt == "wav":
            # meilleur flux audio d'origine, decode en PCM : aucune perte supplementaire
            a += ["-f", "bestaudio/best", "-x", "--audio-format", "wav",
                  "--postprocessor-args", "ExtractAudio:" + q]
        elif fmt == "mp3":
            # si la source est deja en mp3 elle est copiee telle quelle
            a += ["-f", "bestaudio/best", "-x", "--audio-format", "mp3", "--audio-quality", q,
                  "--embed-thumbnail", "--convert-thumbnails", "jpg"]
        else:
            # video + audio assembles SANS reencodage ; -S choisit la qualite
            # (si la resolution demandee n'existe pas, on prend la plus proche en dessous)
            # --remux-video : une source sans image (SoundCloud...) donne quand meme un .mp4
            a += ["-f", "bv*+ba/b", "--merge-output-format", "mp4", "--remux-video", "mp4"] + (["-S", q] if q else [])
        return a

    def run(self, args):
        """Lance yt-dlp, renvoie (code, derniere_erreur, fichiers)."""
        files, last_err = [], ""
        self.n_errors = 0
        try:
            self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         creationflags=NO_WINDOW, env=env(), text=True,
                                         encoding="utf-8", errors="replace", bufsize=1)
        except OSError:
            return 1, "ERROR: moteur introuvable", []
        with open(LOG_FILE, "a", encoding="utf-8") as lf:
            for line in self.proc.stdout:
                line = line.rstrip()
                lf.write(line + "\n")
                if self.stop.is_set():
                    self.proc.kill()
                    break
                if line.startswith("@@FILE "):
                    files.append(line[7:])
                    self.files.append(line[7:])
                    self.log("  ✔ " + Path(line[7:]).name, "ok")
                elif line.startswith("[download] Destination: "):
                    self.item(Path(line[24:]).stem)
                elif line.startswith("@@ "):
                    pct, speed, eta = (line[3:].split("|") + ["", ""])[:3]
                    try:
                        self.progress(float(pct.strip().rstrip("%")), f"{pct.strip()}   {speed.strip()}   reste {eta.strip()}")
                    except ValueError:
                        pass
                elif line.startswith("ERROR"):
                    last_err = line
                    self.n_errors += 1
                elif line.startswith("[download] Downloading item"):
                    self.log("  " + line[11:], "dim")
                elif "[ExtractAudio]" in line or "[Merger]" in line:
                    self.progress(100, "Conversion / assemblage...")
        code = self.proc.wait()
        self.proc = None
        return code, last_err, files

    def download(self, url, fmt, out, extra_args=None, out_tmpl=None, label=None, need_file=False, quiet=False):
        """1er essai normal, 2e essai (erreurs reseau passageres), puis si le site
        demande une connexion : essais avec la session de chaque navigateur."""
        # titre seul -> directement dans le dossier ; playlist / album -> sous-dossier a son nom
        if "soundcloud.com" in url and "/sets/" not in url and not label:
            # son de maison de disques : chiffre (DRM) ou extrait de 30 s seulement sur SoundCloud
            # -> meme methode que Spotify, on prend la version officielle complete
            meta = soundcloud_meta(url)
            if meta and not meta[2]:
                self.log("  Son protege / extrait de 30 s sur SoundCloud : recherche de la version complete...", "dim")
                return self.from_ytmusic(meta[0], meta[1], fmt, out)
        tmpl = out_tmpl or "%(playlist_title|.).100B/%(title).180B.%(ext)s"
        base = self.base_args(fmt) + ["-P", out, "-o", tmpl] + (extra_args or [])
        attempts = [[], []] + [["--cookies-from-browser", b] for b in BROWSERS]
        err = ""
        for i, extra in enumerate(attempts):
            if self.stop.is_set():
                return False
            if extra:
                if not AUTH_RE.search(err):
                    break  # pas un probleme de connexion : inutile d'essayer les navigateurs
                self.log(f"  Nouvel essai avec ta session {extra[1]}...", "dim")
            elif i:
                self.log("  Nouvel essai...", "dim")
            code, e, files = self.run(base + extra + ["--", url])
            if files or (code == 0 and not need_file):
                if files and self.n_errors:  # playlist : un element supprime / prive a ete saute
                    self.log(f"  {self.n_errors} element(s) indisponible(s) ignore(s) (supprime, prive ou bloque)", "dim")
                return True
            if not (extra and re.search(r"cookie|dpapi|decrypt|browser|keyring", e, re.I)):  # garder l'erreur utile
                err = e or err
        if not quiet:
            self.log("  ECHEC " + (label or url) + "\n    " + humanize(err), "err")
        return False

    def from_ytmusic(self, artist, title, fmt, dest):
        """Recupere un titre (artiste + titre) sur YouTube Music, sinon recherche YouTube."""
        name = safe_name(title if f"{artist.lower()} -" in title.lower() else f"{artist} - {title}")
        q = urllib.parse.quote(f"{artist} {title}")
        tmpl = name + ".%(ext)s"
        return self.download(f"https://music.youtube.com/search?q={q}#songs", fmt, dest,
                             ["--playlist-items", "1"], tmpl, label=name, need_file=True, quiet=True) or \
            self.download(f"ytsearch1:{artist} - {title}", fmt, dest, None, tmpl, label=name, need_file=True)

    def convert(self, src, fmt, out):
        """Fichier video/audio du PC -> WAV ou MP3 (on garde la piste audio telle quelle,
        seule la conversion de format demandee est faite)."""
        src = Path(src)
        self.item(src.stem)
        ff = Path(find_ffmpeg())
        probe = ff / ("ffprobe" + EXE)
        try:
            dur = float(subprocess.run([str(probe), "-v", "error", "-show_entries", "format=duration",
                                        "-of", "csv=p=0", str(src)], capture_output=True, text=True,
                                       creationflags=NO_WINDOW).stdout.strip() or 0)
        except (ValueError, OSError):
            dur = 0
        q = QUALITIES[fmt].get(self.quality) or next(iter(QUALITIES[fmt].values()))
        dest = unique_path(Path(out) / f"{src.stem}.{fmt}")
        codec = q.split() if fmt == "wav" else ["-c:a", "libmp3lame", "-b:a", q.lower()]
        args = [str(ff / ("ffmpeg" + EXE)), "-hide_banner", "-nostdin", "-y", "-i", str(src), "-map", "0:a:0", "-vn",
                "-map_metadata", "0", *codec, "-progress", "pipe:1", "-nostats", str(dest)]
        self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW,
                                     text=True, encoding="utf-8", errors="replace")
        threading.Thread(target=self.proc.stderr.read, daemon=True).start()  # evite un blocage du tuyau
        for line in self.proc.stdout:
            if self.stop.is_set():
                self.proc.kill()
                break
            if line.startswith("out_time_us=") and dur:
                try:
                    pct = min(100.0, int(line.split("=")[1]) / 1e6 / dur * 100)
                    self.progress(pct, f"Conversion {pct:.0f} %")
                except ValueError:
                    pass
        code = self.proc.wait()
        self.proc = None
        if code == 0 and dest.exists():
            self.files.append(str(dest))
            self.log("  ✔ " + dest.name, "ok")
            return True
        dest.unlink(missing_ok=True)
        if not self.stop.is_set():
            self.log(f"  ECHEC {src.name}\n    Ce fichier ne contient pas de piste audio lisible.", "err")
        return False

    def music(self, url, fmt, out):
        """Spotify / Apple Music : contenus proteges (DRM), on lit titre + artiste
        puis on recupere la version officielle sur YouTube Music."""
        service = "Apple Music" if "apple.com" in url else "Spotify"
        self.log(f"  Lecture du lien {service}...", "dim")
        folder, tracks = (apple_tracks if service == "Apple Music" else spotify_tracks)(url)
        dest = str(Path(out) / folder) if folder else out
        self.log(f"  {len(tracks)} titre(s) trouves", "dim")
        ok = 0
        for n, (artist, title) in enumerate(tracks, 1):
            if self.stop.is_set():
                break
            name = safe_name(f"{artist} - {title}")
            self.status(f"{service} : titre {n}/{len(tracks)}")
            self.item(name)
            # 1) YouTube Music (version officielle 'audio'), 2) recherche YouTube classique
            if self.from_ytmusic(artist, title, fmt, dest):
                ok += 1
        return ok == len(tracks)


def humanize(err):
    e = err.lower()
    if "no video formats" in e or "there is no video" in e:
        return "Ce lien ne contient ni video ni son (publication avec seulement des photos)."
    if "private" in e or "login" in e or "cookies" in e or "sign in" in e:
        nav = "Safari, Chrome ou Firefox" if MAC else "Firefox ou Edge"
        if "not a bot" in e or "confirm you" in e:
            return (f"Le site demande de verifier que tu n'es pas un robot. Ouvre-le une fois dans {nav} "
                    "(connecte-toi si besoin) puis relance : l'appli reutilise automatiquement ta session.")
        return (f"Contenu prive ou reserve aux comptes connectes. Connecte-toi au site dans {nav} "
                "puis relance (l'appli reutilise automatiquement ta session).")
    if "not available" in e or "removed" in e or "unavailable" in e:
        return "La video/le son n'est pas disponible (supprime, bloque dans ton pays ou prive)."
    if "unsupported url" in e:
        return "Lien non reconnu. Copie le lien directement depuis la barre d'adresse ou le bouton Partager."
    if "drm" in e:
        return "Ce contenu est protege (DRM) et ne peut pas etre telecharge."
    if "ffmpeg" in e or "moteur introuvable" in e:
        return "Il manque des fichiers de l'appli : reinstalle-la avec le Setup."
    if not err:
        return "Erreur inconnue (details dans dernier_telechargement.log)."
    return err.replace("ERROR: ", "")


# ---------------------------------------------------------------- interface

