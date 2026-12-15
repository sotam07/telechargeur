"""Teste le moteur du Telechargeur sur tests/links.json (Windows ou Mac).

python tests/run_links.py <dossier_sortie> [--only YouTube,TikTok]
Ecrit <dossier_sortie>/resultats.json et resultats.md. Les fichiers telecharges
sont controles (format, piste video, duree) puis effaces pour garder de la place.
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import core  # noqa: E402

OUT = Path(sys.argv[1]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
only = sys.argv[sys.argv.index("--only") + 1].split(",") if "--only" in sys.argv else None
LFILE = Path(sys.argv[sys.argv.index("--links") + 1]) if "--links" in sys.argv else ROOT / "tests" / "links.json"
LINKS = [l for l in json.loads(LFILE.read_text(encoding="utf-8"))
         if not only or l["p"] in only]
PROBE = str(core.BIN / ("ffprobe" + core.EXE))
QUAL = {"1080p": "1080p", "720p": "720p"}


def probe(f):
    r = subprocess.run([PROBE, "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,sample_rate"
                        ":format=duration", "-of", "json", f], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
    except ValueError:
        return {}
    v = [s for s in d.get("streams", []) if s.get("codec_type") == "video" and s.get("codec_name") not in ("mjpeg", "png")]
    a = [s for s in d.get("streams", []) if s.get("codec_type") == "audio"]
    return {"dur": float(d.get("format", {}).get("duration") or 0), "video": v[0] if v else None, "audio": a[0] if a else None}


def check(fmt, f, info, music=False):
    """Renvoie None si le fichier est bon, sinon la raison."""
    ext = Path(f).suffix.lower().lstrip(".")
    if not info:
        return "fichier illisible"
    if info["dur"] < 1:
        return f"duree trop courte ({info['dur']:.1f} s)"
    if not info["audio"]:
        return "pas de son"
    if music and 29 <= info["dur"] <= 31:
        return "extrait de 30 s seulement"
    if fmt in ("wav", "mp3"):
        if ext != fmt:
            return f"extension .{ext} au lieu de .{fmt}"
        want = "pcm" if fmt == "wav" else "mp3"
        if not info["audio"]["codec_name"].startswith(want):
            return f"codec audio {info['audio']['codec_name']}"
    else:
        if ext != "mp4":
            return f"extension .{ext} au lieu de .mp4"
    return None


def main():
    logs = []
    e = core.Engine(None, lambda m, tag=None: logs.append(m), lambda p, s: None, lambda s: None)
    e.update()
    e.ready.set()
    orig = core.spotify_tracks, core.apple_tracks
    results = []
    for n, l in enumerate(LINKS, 1):
        dest = OUT / f"{n:02d}"
        shutil.rmtree(dest, ignore_errors=True)
        e.quality = l.get("q")
        e.files, logs[:] = [], []
        lim = l.get("limit")
        lu = []
        if lim:  # liste complete lue, mais seulement les premiers titres telecharges
            def cut(f):
                def g(u):
                    folder, tr = f(u)
                    lu.append(len(tr))
                    return folder, tr[:lim]
                return g
            core.spotify_tracks, core.apple_tracks = cut(orig[0]), cut(orig[1])
        t = time.time()
        try:
            if "spotify.com" in l["u"] or "music.apple.com" in l["u"]:
                ok = e.music(l["u"], l["f"], str(dest))
            else:
                ok = e.download(l["u"], l["f"], str(dest), extra_args=["--playlist-items", f"1-{lim}"] if lim else None)
            err = ""
        except Exception as ex:
            ok, err = False, f"exception : {ex}"
        core.spotify_tracks, core.apple_tracks = orig
        secs = round(time.time() - t)
        files, problems = [], []
        for f in e.files:
            info = probe(f)
            bad = check(l["f"], f, info, l["p"] in ("SoundCloud", "Spotify", "Apple Music"))
            v = info.get("video") if info else None
            files.append({"nom": Path(f).name, "duree": round(info.get("dur", 0)) if info else 0,
                          "video": f"{v['width']}x{v['height']} {v['codec_name']}" if v else "",
                          "audio": (info["audio"]["codec_name"] + " " + str(info["audio"].get("sample_rate", "")))
                          if info and info.get("audio") else "", "probleme": bad})
            if bad:
                problems.append(bad)
        expected = lim or 1
        if not err and len(e.files) < expected:
            err = next((x.strip() for x in logs if x.strip().startswith(("ECHEC", "Ce ", "Contenu", "La video", "Lien",
                                                                            "Il manque", "Erreur"))), "") or \
                  " / ".join(x.strip() for x in logs if "ECHEC" in x or x.startswith("    "))[-300:]
        good = len(e.files) >= expected and not problems
        r = dict(n=n, plateforme=l["p"], type=l["t"], format=l["f"], qualite=l.get("q") or "", ok=good, secondes=secs,
                 fichiers=files, erreur=err or "; ".join(problems), titres_lus=lu[0] if lu else None,
                 nouvel_essai=sum("essai" in x for x in logs), url=l["u"],
                 brut=[x.strip()[:300] for x in logs if "ERROR" in x or "WARNING" in x][-4:])
        results.append(r)
        print(f"{'OK   ' if good else 'ECHEC'} {n:02d} {l['p']:<11} {l['t']:<34} {l['f']:<4} {secs:>4}s "
              f"{files[0]['video'] if files else ''} {r['erreur'][:120]}", flush=True)
        shutil.rmtree(dest, ignore_errors=True)
    system = f"{platform.system()} {platform.machine()}"
    (OUT / "resultats.json").write_text(json.dumps({"systeme": system, "resultats": results}, indent=1,
                                                   ensure_ascii=False), encoding="utf-8")
    lines = [f"# Tests Telechargeur - {system}", ""]
    for p in dict.fromkeys(r["plateforme"] for r in results):
        rs = [r for r in results if r["plateforme"] == p]
        lines.append(f"- **{p}** : {sum(r['ok'] for r in rs)}/{len(rs)}")
    lines.append(f"\n**Total : {sum(r['ok'] for r in results)}/{len(results)}**\n")
    for r in results:
        if not r["ok"]:
            lines.append(f"- ECHEC {r['plateforme']} / {r['type']} ({r['format']}) : {r['erreur']}  \n  {r['url']}")
    (OUT / "resultats.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
