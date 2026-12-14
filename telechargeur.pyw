"""Telechargeur - interface."""
import os
import queue
import re
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

import sys

from core import (APP_DIR, APP_VERSION, LOG_FILE, MAC, QUALITIES, VIDEO_EXT, WIN, Engine,
                  downloads_dir, find_ffmpeg, load_config, save_config)

try:  # glisser-deposer de fichiers
    from tkinterdnd2 import DND_FILES, TkinterDnD
except Exception:
    DND_FILES = TkinterDnD = None

APP_ID = "prodbysotam.Telechargeur"
ctk.set_appearance_mode("dark")  # avant la creation des fenetres : barre de titre sombre

# ---- palette
BG = "#0e0f13"
CARD = "#17181f"
CARD2 = "#1f2029"
LINE = "#2a2c37"
TXT = "#f2f3f7"
MUTED = "#8b8fa3"
ACC = "#7c5cff"       # violet
ACC_H = "#6a4af0"
ACC2 = "#ff4fa3"      # rose (degrade du logo)
OK, OK_BG = "#3ddc97", "#10291f"
RUN, RUN_BG = "#8fb4ff", "#141d33"
ERR, ERR_BG = "#ff6b81", "#2d1219"
FONT = "Segoe UI" if WIN else ("Helvetica Neue" if MAC else "DejaVu Sans")
MONO = "Consolas" if WIN else ("Menlo" if MAC else "DejaVu Sans Mono")

FORMATS = {"WAV": "wav", "MP3": "mp3", "MP4 video": "mp4"}


def open_path(p):
    if WIN:
        os.startfile(p)
    else:
        subprocess.Popen(["open" if MAC else "xdg-open", p])


def is_file(s):
    try:
        return Path(s).is_file()
    except (OSError, ValueError):
        return False


Base = (type("Base", (ctk.CTk, TkinterDnD.DnDWrapper), {}) if TkinterDnD else ctk.CTk)


class App(Base):
    def __init__(self):
        super().__init__()
        if TkinterDnD:
            try:
                self.TkdndVersion = TkinterDnD._require(self)
            except Exception:
                pass
        self.cfg = load_config()
        old = self.cfg.get("out", "")
        if not old or old.rstrip("\\/").lower().endswith("downloads\\telechargeur"):
            self.cfg["out"] = downloads_dir()
        self.title("Telechargeur")
        self.geometry("760x700")
        self.minsize(640, 620)
        self.configure(fg_color=BG)
        ico = APP_DIR / "icone.ico"
        if WIN and ico.exists():  # customtkinter remet sa propre icone apres ~200 ms
            self.after(260, lambda: self.iconbitmap(str(ico)))
        self.q = queue.Queue()
        self.busy = False
        self.last_file = None
        self.out = self.cfg["out"]
        self.build()
        self.engine = Engine(None, self.qlog, self.qprog, self.qstat, lambda n: self.q.put(("item", n, None)))
        threading.Thread(target=self.engine.update, daemon=True).start()
        self.after(80, self.pump)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(500, self.ensure_shown)
        self.after(1500, self.ensure_shown)

    def ensure_shown(self):
        if self.state() in ("iconic", "withdrawn"):
            self.deiconify()
        self.lift()
        self.focus_force()

    # ------------------------------------------------------------ construction
    def build(self):
        wrap = ctk.CTkFrame(self, fg_color=BG)
        wrap.pack(fill="both", expand=True, padx=26, pady=(20, 18))
        self.wrap = wrap

        # en-tete
        head = ctk.CTkFrame(wrap, fg_color="transparent")
        head.pack(fill="x")
        logo = ctk.CTkFrame(head, width=38, height=38, corner_radius=11, fg_color=ACC)
        logo.pack(side="left")
        logo.pack_propagate(False)
        ctk.CTkLabel(logo, text="↓", font=(FONT, 22, "bold"), text_color="white").pack(expand=True)
        tt = ctk.CTkFrame(head, fg_color="transparent")
        tt.pack(side="left", padx=12)
        ctk.CTkLabel(tt, text="Telechargeur", font=(FONT, 20, "bold"), text_color=TXT).pack(anchor="w")
        ctk.CTkLabel(tt, text="YouTube  ·  SoundCloud  ·  Spotify  ·  Apple Music  ·  Instagram  ·  TikTok",
                     font=(FONT, 11), text_color=MUTED).pack(anchor="w")

        # zone des liens
        box = ctk.CTkFrame(wrap, fg_color=CARD, corner_radius=16, border_width=1, border_color=LINE)
        box.pack(fill="x", pady=(18, 0))
        self.urls = ctk.CTkTextbox(box, height=104, fg_color=CARD, text_color=TXT, font=(MONO, 13),
                                   border_width=0, corner_radius=16, wrap="none")
        self.urls.pack(fill="x", padx=6, pady=(6, 0))
        self.hint = ctk.CTkLabel(box, text="Colle tes liens ici (un par ligne)   ou glisse une video pour la convertir en audio",
                                 font=(FONT, 12), text_color=MUTED)
        self.hint.place(x=20, y=16)
        tb = self.urls._textbox
        # curseur bien visible (sinon noir sur fond sombre : on croit qu'on ne peut pas ecrire)
        tb.configure(insertbackground=TXT, insertwidth=2, selectbackground=ACC, selectforeground="white",
                     undo=True)
        self.hint.bind("<Button-1>", lambda e: self.focus_links())
        self.urls.bind("<KeyRelease>", lambda e: self.update_hint())
        tb.bind("<FocusIn>", lambda e: self.hint.place_forget(), add="+")
        tb.bind("<FocusOut>", lambda e: self.update_hint(), add="+")
        self.urls.bind("<Control-Return>", lambda e: (self.start(), "break"))
        # menu clic droit : Coller / Copier / Couper / Tout selectionner / Vider
        self.menu = tk.Menu(self, tearoff=0, bg=CARD2, fg=TXT, activebackground=ACC, activeforeground="white",
                            bd=0, font=(FONT, 11))
        self.menu.add_command(label="Coller", command=self.paste_here)
        self.menu.add_command(label="Copier", command=lambda: tb.event_generate("<<Copy>>"))
        self.menu.add_command(label="Couper", command=lambda: tb.event_generate("<<Cut>>"))
        self.menu.add_separator()
        self.menu.add_command(label="Tout selectionner", command=lambda: tb.tag_add("sel", "1.0", "end-1c"))
        self.menu.add_command(label="Vider", command=self.clear)
        for w in (tb, self.hint):
            for ev in (("<Button-2>", "<Control-Button-1>") if MAC else ("<Button-3>",)):
                w.bind(ev, self.popup)
        tools = ctk.CTkFrame(box, fg_color="transparent")
        tools.pack(fill="x", padx=12, pady=(2, 10))
        self.pill(tools, "Coller", self.paste).pack(side="right")
        self.pill(tools, "Video → audio", self.pick_files).pack(side="right", padx=8)
        self.pill(tools, "Vider", self.clear).pack(side="right")

        # format + qualite
        opts = ctk.CTkFrame(wrap, fg_color=CARD, corner_radius=16, border_width=1, border_color=LINE)
        opts.pack(fill="x", pady=(14, 0))
        r1 = ctk.CTkFrame(opts, fg_color="transparent")
        r1.pack(fill="x", padx=16, pady=(14, 8))
        ctk.CTkLabel(r1, text="Format", font=(FONT, 12), text_color=MUTED, width=70, anchor="w").pack(side="left")
        inv = {v: k for k, v in FORMATS.items()}
        self.fmt_btn = ctk.CTkSegmentedButton(
            r1, values=list(FORMATS), command=lambda v: self.on_fmt(), font=(FONT, 13, "bold"), height=34,
            corner_radius=10, fg_color=CARD2, unselected_color=CARD2, unselected_hover_color=LINE,
            selected_color=ACC, selected_hover_color=ACC_H, text_color=TXT)
        self.fmt_btn.pack(side="left", fill="x", expand=True)
        self.fmt_btn.set(inv.get(self.cfg.get("fmt", "wav"), "WAV"))
        r2 = ctk.CTkFrame(opts, fg_color="transparent")
        r2.pack(fill="x", padx=16, pady=(0, 8))
        ctk.CTkLabel(r2, text="Qualite", font=(FONT, 12), text_color=MUTED, width=70, anchor="w").pack(side="left")
        self.qmenu = ctk.CTkOptionMenu(r2, values=["-"], command=lambda v: self.remember_quality(), height=34,
                                       corner_radius=10, fg_color=CARD2, button_color=CARD2,
                                       button_hover_color=LINE, text_color=TXT, font=(FONT, 13),
                                       dropdown_fg_color=CARD2, dropdown_hover_color=LINE,
                                       dropdown_text_color=TXT, dropdown_font=(FONT, 13), dynamic_resizing=False)
        self.qmenu.pack(side="left", fill="x", expand=True)
        r3 = ctk.CTkFrame(opts, fg_color="transparent")
        r3.pack(fill="x", padx=16, pady=(0, 14))
        ctk.CTkLabel(r3, text="Dossier", font=(FONT, 12), text_color=MUTED, width=70, anchor="w").pack(side="left")
        self.out_lbl = ctk.CTkLabel(r3, text="", font=(FONT, 13, "bold"), text_color=TXT, anchor="w")
        self.out_lbl.pack(side="left", fill="x", expand=True)
        self.pill(r3, "Changer", self.choose).pack(side="right")
        self.pill(r3, "Ouvrir", self.open_out).pack(side="right", padx=8)
        self.refresh_out()
        self.on_fmt()

        # bouton principal
        self.go = ctk.CTkButton(wrap, text="Telecharger", command=self.start, height=52, corner_radius=14,
                                fg_color=ACC, hover_color=ACC_H, text_color="white", font=(FONT, 17, "bold"))
        self.go.pack(fill="x", pady=(16, 0))

        # carte d'etat
        self.card = ctk.CTkFrame(wrap, fg_color=CARD, corner_radius=16, border_width=1, border_color=LINE)
        self.card.pack(fill="x", pady=(14, 0))
        top = ctk.CTkFrame(self.card, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(14, 0))
        self.dot = ctk.CTkLabel(top, text="●", font=(FONT, 16), text_color=MUTED, width=18)
        self.dot.pack(side="left")
        self.ctitle = ctk.CTkLabel(top, text="", font=(FONT, 16, "bold"), text_color=TXT, anchor="w")
        self.ctitle.pack(side="left", padx=(6, 0), fill="x", expand=True)
        self.show_btn = ctk.CTkButton(top, text="Afficher le fichier", command=self.show_file, height=30,
                                      corner_radius=15, fg_color=OK, hover_color="#33c487", text_color="#06140d",
                                      font=(FONT, 12, "bold"), width=140)
        self.csub = ctk.CTkLabel(self.card, text="", font=(FONT, 12), text_color=MUTED, anchor="w",
                                 justify="left", wraplength=640)
        self.csub.pack(fill="x", padx=18, pady=(2, 0))
        self.bar = ctk.CTkProgressBar(self.card, height=8, corner_radius=4, fg_color=CARD2, progress_color=ACC)
        self.bar.set(0)
        self.cstat = ctk.CTkLabel(self.card, text="", font=(FONT, 11), text_color=MUTED, anchor="w")
        self.cstat.pack(fill="x", padx=18, pady=(0, 12))
        self.set_card("idle", "Pret", "Colle un lien, choisis le format, puis clique sur Telecharger.")

        # details
        self.logw = ctk.CTkTextbox(wrap, fg_color=CARD, text_color=MUTED, font=(MONO, 11), corner_radius=16,
                                   border_width=1, border_color=LINE, height=90, wrap="word", state="disabled")
        self.logw.pack(fill="both", expand=True, pady=(14, 0))
        lt = self.logw._textbox
        lt.tag_config("ok", foreground=OK)
        lt.tag_config("err", foreground=ERR)
        lt.tag_config("dim", foreground=MUTED)
        lt.tag_config("head", foreground=TXT)
        ctk.CTkLabel(wrap, text=f"v{APP_VERSION}", font=(FONT, 10), text_color="#5b5f70").pack(anchor="w", pady=(8, 0))

        if DND_FILES:
            for w in (self, wrap, box, self.urls, self.urls._textbox, self.card):
                try:
                    w.drop_target_register(DND_FILES)
                    w.dnd_bind("<<Drop>>", self.on_drop)
                except Exception:
                    pass

    def pill(self, parent, text, cmd):
        return ctk.CTkButton(parent, text=text, command=cmd, height=30, corner_radius=15, fg_color=CARD2,
                             hover_color=LINE, text_color=TXT, font=(FONT, 12), width=10)

    def update_hint(self):
        if self.urls.get("1.0", "end").strip() or self.focus_get() == self.urls._textbox:
            self.hint.place_forget()
        else:
            self.hint.place(x=20, y=16)

    def focus_links(self):
        self.hint.place_forget()
        self.urls._textbox.focus_set()
        self.urls._textbox.mark_set("insert", "end-1c")

    def popup(self, event):
        self.focus_links()
        tb = self.urls._textbox
        has_sel = bool(tb.tag_ranges("sel"))
        self.menu.entryconfigure("Copier", state="normal" if has_sel else "disabled")
        self.menu.entryconfigure("Couper", state="normal" if has_sel else "disabled")
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()
        return "break"

    def paste_here(self):
        """Colle a l'endroit du curseur (remplace la selection s'il y en a une)."""
        try:
            t = self.clipboard_get()
        except tk.TclError:
            return
        tb = self.urls._textbox
        if tb.tag_ranges("sel"):
            tb.delete("sel.first", "sel.last")
        tb.insert("insert", t.strip())
        self.update_hint()

    def set_card(self, kind, title, sub="", show=False):
        col, bg = {"idle": (MUTED, CARD), "run": (RUN, RUN_BG), "ok": (OK, OK_BG), "err": (ERR, ERR_BG)}[kind]
        self.card.configure(fg_color=bg, border_color=col if kind != "idle" else LINE)
        self.dot.configure(text_color=col)
        self.ctitle.configure(text=title)
        self.csub.configure(text=sub)
        if kind == "run":
            self.bar.pack(fill="x", padx=18, pady=(10, 4), before=self.cstat)
        else:
            self.bar.stop()
            self.bar.pack_forget()
            self.cstat.configure(text="")
        if show:
            self.show_btn.pack(side="right")
        else:
            self.show_btn.pack_forget()

    def refresh_out(self):
        p = self.out
        self.out_lbl.configure(text="Telechargements" if os.path.normcase(p) == os.path.normcase(downloads_dir()) else p)

    # ------------------------------------------------------------ evenements (thread -> interface)
    def qlog(self, msg, tag=None): self.q.put(("log", msg, tag))
    def qprog(self, pct, txt): self.q.put(("prog", pct, txt))
    def qstat(self, txt): self.q.put(("stat", txt, None))

    def pump(self):
        try:
            while True:
                kind, a, b = self.q.get_nowait()
                if kind == "log":
                    self.logw.configure(state="normal")
                    self.logw._textbox.insert("end", a + "\n", b)
                    self.logw.see("end")
                    self.logw.configure(state="disabled")
                elif kind == "prog":
                    if self.bar.cget("mode") == "indeterminate":
                        self.bar.stop()
                        self.bar.configure(mode="determinate")
                    self.bar.set(max(0, min(1, a / 100)))
                    self.cstat.configure(text=b)
                elif kind == "stat":
                    if self.busy:
                        self.csub.configure(text=a)
                elif kind == "item":
                    self.csub.configure(text=a)
                elif kind == "title":
                    self.ctitle.configure(text=a)
                elif kind == "wait":
                    self.bar.configure(mode="indeterminate")
                    self.bar.start()
                    self.cstat.configure(text=a)
                elif kind == "done":
                    self.finish(*a)
        except queue.Empty:
            pass
        self.after(80, self.pump)

    def finish(self, files, failed, stopped):
        self.busy = False
        self.go.configure(text="Telecharger", fg_color=ACC, hover_color=ACC_H)
        where = self.out_lbl.cget("text")
        if stopped:
            self.set_card("idle", "Arrete", f"{len(files)} fichier(s) termine(s) avant l'arret.", bool(files))
        elif files and not failed:
            self.urls.delete("1.0", "end")
            self.update_hint()
            n = len(files)
            self.set_card("ok", "Telecharge !" if n == 1 else f"{n} fichiers telecharges !",
                          f"{Path(files[-1]).name}\ndans {where}", True)
        elif files:
            self.set_card("err", f"{len(files)} reussi(s), {failed} echec(s)",
                          f"Les fichiers reussis sont dans {where}. La raison des echecs est en bas.", True)
        else:
            self.set_card("err", "Echec", "La raison est indiquee juste en dessous.")
        self.last_file = files[-1] if files else None
        if not WIN:
            self.bell()
            return
        try:
            import ctypes
            import winsound
            winsound.MessageBeep(0x40 if files else 0x10)
            ctypes.windll.user32.FlashWindow(int(self.wm_frame(), 16), True)
        except Exception:
            pass

    # ------------------------------------------------------------ actions
    def fmt(self):
        return FORMATS[self.fmt_btn.get()]

    def on_fmt(self):
        opts = list(QUALITIES[self.fmt()])
        self.qmenu.configure(values=opts)
        saved = self.cfg.get("quality", {}).get(self.fmt())
        self.qmenu.set(saved if saved in opts else opts[0])

    def remember_quality(self):
        self.cfg["fmt"] = self.fmt()
        self.cfg.setdefault("quality", {})[self.fmt()] = self.qmenu.get()
        save_config(self.cfg)

    def paste(self):
        try:
            t = self.clipboard_get().strip()
        except tk.TclError:
            return
        cur = self.urls.get("1.0", "end").strip()
        self.urls.insert("end", ("\n" if cur else "") + t)
        self.update_hint()

    def clear(self):
        self.urls.delete("1.0", "end")
        self.update_hint()

    def on_drop(self, event):
        files = [f for f in self.tk.splitlist(event.data) if is_file(f)]
        if files:
            self.start(files)
        return event.action

    def pick_files(self):
        files = filedialog.askopenfilenames(title="Choisis une ou plusieurs videos a convertir en audio",
                                            filetypes=[("Videos et audios", " ".join("*" + e for e in sorted(VIDEO_EXT))),
                                                       ("Tous les fichiers", "*.*")])
        if files:
            self.start(list(files))

    def choose(self):
        d = filedialog.askdirectory(initialdir=self.out)
        if d:
            self.out = os.path.normpath(d)
            self.cfg["out"] = self.out
            save_config(self.cfg)
            self.refresh_out()

    def open_out(self):
        Path(self.out).mkdir(parents=True, exist_ok=True)
        open_path(self.out)

    def show_file(self):
        if self.last_file and Path(self.last_file).exists():
            if WIN:
                subprocess.Popen(["explorer", "/select,", os.path.normpath(self.last_file)])
            else:
                subprocess.Popen(["open", "-R", self.last_file])
        else:
            self.open_out()

    def start(self, local_files=None):
        if self.busy:
            if local_files:
                return
            self.engine.stop.set()
            if self.engine.proc:
                self.engine.proc.kill()
            self.csub.configure(text="Arret en cours...")
            return
        if local_files:
            items = list(local_files)
        else:
            items = []
            for line in self.urls.get("1.0", "end").splitlines():
                line = line.strip().strip('"')
                if is_file(line):
                    items.append(line)
                else:
                    items += [u for u in line.split() if u.startswith("http")]
        if not items:
            self.set_card("err", "Aucun lien", "Colle d'abord un lien dans la case du haut (ou glisse une video).")
            return
        if any(is_file(i) for i in items) and self.fmt() == "mp4":
            self.fmt_btn.set("WAV")
            self.on_fmt()
        self.remember_quality()
        self.engine.quality = self.qmenu.get()
        self.busy = True
        self.engine.stop.clear()
        self.engine.files = []
        self.go.configure(text="Arreter", fg_color="#3a3c4a", hover_color="#4a4c5c")
        conv = all(is_file(i) for i in items)
        self.set_card("run", "Conversion lancee..." if conv else "Telechargement lance...", "Preparation...")
        self.q.put(("wait", "Analyse...", None))
        self.logw.configure(state="normal")
        self.logw.delete("1.0", "end")
        self.logw.configure(state="disabled")
        threading.Thread(target=self.worker, args=(items, self.fmt(), self.out), daemon=True).start()

    def worker(self, items, fmt, out):
        LOG_FILE.write_text("", encoding="utf-8")
        failed = 0
        try:
            Path(out).mkdir(parents=True, exist_ok=True)
            if not self.engine.ready.is_set():
                self.qstat("Mise a jour du moteur, encore quelques secondes...")
                self.engine.ready.wait(200)
            if not find_ffmpeg():
                self.qlog("Il manque des fichiers de l'appli : reinstalle-la.", "err")
                failed, items = len(items), []
            for i, it in enumerate(items, 1):
                if self.engine.stop.is_set():
                    break
                local = is_file(it)
                n = f"  ({i}/{len(items)})" if len(items) > 1 else ""
                self.q.put(("title", ("Conversion en cours" if local else "Telechargement en cours") + n, None))
                self.qlog(f"[{i}/{len(items)}] {it}", "head")
                self.qstat("Lecture du fichier..." if local else "Analyse du lien...")
                self.q.put(("wait", "Analyse...", None))
                try:
                    if local:
                        good = self.engine.convert(it, fmt if fmt in ("wav", "mp3") else "wav", out)
                    elif re.search(r"spotify\.com|music\.apple\.com", it):
                        good = self.engine.music(it, fmt, out)
                    else:
                        good = self.engine.download(it, fmt, out)
                except Exception as e:
                    self.qlog(f"  ECHEC {e}", "err")
                    good = False
                failed += not good
        finally:
            self.q.put(("done", (list(self.engine.files), failed, self.engine.stop.is_set()), None))

    def on_close(self):
        self.engine.stop.set()
        if self.engine.proc:
            try:
                self.engine.proc.kill()
            except Exception:
                pass
        self.destroy()


def selftest():
    """Verification sans interface (utilisee par la fabrication Mac) :
    telechargement SoundCloud en MP3 + conversion d'une video generee en WAV."""
    import tempfile
    out = tempfile.mkdtemp()
    e = Engine(None, lambda m, tag=None: print(m), lambda p, t: None, lambda t: print(t))
    print("ffmpeg :", find_ffmpeg())
    e.update()
    e.quality = None
    ok = e.download("https://soundcloud.com/forss/flickermood", "mp3", out)
    ff = find_ffmpeg()
    vid = os.path.join(out, "test.mp4")
    subprocess.run([os.path.join(ff, "ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc=d=3", "-f", "lavfi",
                    "-i", "sine=d=3", "-shortest", "-c:v", "mpeg4", "-c:a", "aac", vid], check=True)
    ok2 = e.convert(vid, "wav", out)
    print("fichiers :", e.files)
    print("SELFTEST", "OK" if ok and ok2 else "ECHEC")
    sys.exit(0 if ok and ok2 else 1)


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass
    app = App()
    if "--demo" in sys.argv:  # captures d'ecran automatiques (fabrication Mac) : colle un lien et lance
        url = sys.argv[sys.argv.index("--demo") + 1]
        app.after(2500, lambda: (app.urls.insert("1.0", url), app.update_hint(), app.start()))
    app.mainloop()
