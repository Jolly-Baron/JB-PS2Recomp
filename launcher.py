"""JB PS2Recomp - launcher window (glue)."""

import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

# JB: embeddable sys.path - python313._pth replaces sys.path with the python.exe folder;
# the script's own folder is NOT added, so sibling modules are invisible
# without this. Insert the launcher's directory before the first import.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine import (BASE_DIR, Engine, Runner, run_streaming, load_profiles, write_profile, resolve_source_iso, DISCS_DIR)
from theme import (C, MONO, UI, apply_theme, button)

import dialogs
import ui_settings
import ui_controls
import ui_summary
import ui_output

TAB_SETTINGS, TAB_CONTROLS, TAB_SUMMARY, TAB_OUTPUT = range(4)
UI_SETTINGS = BASE_DIR / "launcher_settings.json"
_MUTEX = None

STATE_LABEL = {"ready": "Ready", "needs-build": "Needs build", "needs-setup": "Needs setup",
               "no-toolchain": "No toolchain", "no-engine": "No engine"}
STATE_COLOUR = {"ready": C["good"], "needs-build": C["warn"], "needs-setup": C["warn"],
                "no-toolchain": C["bad"], "no-engine": C["bad"]}


class App:
    def __init__(self, root):
        self.root = root
        root.title("JB PS2Recomp")
        root.geometry("1140x800")
        root.minsize(960, 620)
        apply_theme(root)
        self._load_geometry()

        self.engine = None
        self.profiles = []
        self.profile = None
        self.runner = None
        self.busy = False
        self.vars = {}
        self.dirty = False
        self.q = queue.Queue()

        self.key_lines = []
        self.key_items = []
        self.key_vars = {}
        self.key_pending = {}

        self._setup_index = 0
        self._inspect = None

        self._load()
        self._load_brand()
        self._header()
        self._tabs()
        self._reload_profiles()
        self.root.after(60, self._drain)
        self.root.protocol("WM_DELETE_WINDOW", self._close)

    # ------------------------------------------------------------- geometry

    def _load_geometry(self):
        try:
            g = json.loads(UI_SETTINGS.read_text(encoding="utf-8")).get("geometry")
            if g:
                self.root.geometry(g)
        except Exception:
            pass

    def _save_geometry(self):
        try:
            UI_SETTINGS.write_text(json.dumps({"geometry": self.root.geometry()}, indent=2),
                                   encoding="utf-8")
        except Exception:
            pass

    # ---------------------------------------------------------------- brand

    def _load_brand(self):
        if sys.platform == "win32":
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                    "JollyBaron.PS2Recomp.Launcher")
            except Exception:
                pass
        self.logo = None
        self.icon = None
        try:
            p = BASE_DIR / "assets" / "logo.png"
            if p.exists():
                img = tk.PhotoImage(file=str(p))
                factor = max(2, round(img.height() / 100))
                self.logo = img.subsample(factor, factor)
        except Exception:
            self.logo = None
        try:
            p = BASE_DIR / "assets" / "icon.png"
            if p.exists():
                self.icon = tk.PhotoImage(file=str(p))
                self.root.iconphoto(True, self.icon)
        except Exception:
            self.icon = None

    def _load(self):
        try:
            self.engine = Engine()
        except Exception as e:
            messagebox.showerror("Engine", str(e))

    # --------------------------------------------------------------- header

    def _header(self):
        head = tk.Frame(self.root, bg=C["bg"])
        head.pack(fill=tk.X)
        tk.Frame(head, bg=C["gold"], height=2).pack(fill=tk.X)
        tk.Frame(head, bg=C["accent"], height=1).pack(fill=tk.X)

        inner = ttk.Frame(head, padding=(16, 10, 16, 8))
        inner.pack(fill=tk.X)

        left = ttk.Frame(inner)
        left.pack(side=tk.LEFT)
        if self.logo is not None:
            tk.Label(left, image=self.logo, bg=C["bg"], borderwidth=0,
                     highlightthickness=0).pack(side=tk.LEFT, padx=(0, 14))
        text = ttk.Frame(left)
        text.pack(side=tk.LEFT)
        ttk.Label(text, text="JB PS2Recomp", style="Title.TLabel").pack(anchor="w")
        ttk.Label(text, text="JOLLY BARON  /  STATIC RECOMPILATION", style="Brand.TLabel").pack(anchor="w")

        right = ttk.Frame(inner)
        right.pack(side=tk.RIGHT)
        self.lbl_state = ttk.Label(right, text="", foreground=C["muted"])
        self.lbl_state.pack(anchor="e")
        self.lbl_hint = tk.Label(right, text="", bg=C["bg"], fg=C["dim"],
                                 font=("Segoe UI", 8), anchor="e", justify=tk.RIGHT, wraplength=420)
        self.lbl_hint.pack(anchor="e")
        self.lbl_engine = ttk.Label(right, text="", style="Muted.TLabel", font=("Segoe UI", 8))
        self.lbl_engine.pack(anchor="e")
        if self.engine:
            self.lbl_engine.config(text=str(self.engine.root))

        bar = ttk.Frame(self.root, padding=(16, 0, 16, 4))
        bar.pack(fill=tk.X)
        ttk.Label(bar, text="Game").pack(side=tk.LEFT)
        self.var_profile = tk.StringVar()
        self.cmb = ttk.Combobox(bar, textvariable=self.var_profile, state="readonly", width=34)
        self.cmb.pack(side=tk.LEFT, padx=8)
        self.cmb.bind("<<ComboboxSelected>>", lambda e: self._refresh_profile())
        button(bar, "Add", self.do_add_game, "ghost").pack(side=tk.LEFT, padx=2)
        button(bar, "Remove", self.do_remove_game, "ghost").pack(side=tk.LEFT, padx=2)

        self.btn_setup = button(bar, "Setup toolchain", self.do_setup, "normal")
        self.btn_setup.pack(side=tk.LEFT, padx=(16, 4))
        self.btn_build = button(bar, "Build", self.do_build)
        self.btn_build.pack(side=tk.LEFT, padx=4)
        self.btn_play = button(bar, "Play", self.do_play, "primary")
        self.btn_play.pack(side=tk.LEFT, padx=4)

        self.stop_holder = ttk.Frame(bar)
        self.stop_holder.pack(side=tk.LEFT)
        self.btn_stop = button(self.stop_holder, "Stop", self.do_stop, "danger")

        button(bar, "Inspect command", self.do_inspect, "ghost").pack(side=tk.RIGHT, padx=4)

        self.vars["source_iso"] = tk.StringVar(value="")
        bar2 = ttk.Frame(self.root, padding=(16, 0, 16, 8))
        bar2.pack(fill=tk.X)
        bar2.columnconfigure(1, weight=1)
        ttk.Label(bar2, text="Disc image (put images in discs/)").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ge = tk.Entry(bar2, textvariable=self.vars["source_iso"],
                      bg=C["field"], fg=C["ink"], insertbackground=C["accent"],
                      relief=tk.FLAT, highlightthickness=1,
                      highlightbackground=C["line"], highlightcolor=C["accent"], font=MONO)
        ge.grid(row=0, column=1, sticky="ew", padx=(0, 6))
        ge.bind("<KeyRelease>", lambda ev: self._changed())
        button(bar2, "Browse", self._browse_iso, "ghost").grid(row=0, column=2, padx=(0, 6))
        self.lbl_iso = tk.Label(bar2, text="", bg=C["bg"], fg=C["warn"], font=("Segoe UI", 8))
        self.lbl_iso.grid(row=0, column=3, padx=(0, 10))
        button(bar2, "Save", self.save_settings, "primary").grid(row=0, column=4, padx=2)
        button(bar2, "Revert", self.revert_settings, "ghost").grid(row=0, column=5, padx=(2, 6))
        button(bar2, "Reset", self.reset_settings, "ghost").grid(row=0, column=6, padx=(0, 10))
        self.lbl_dirty = tk.Label(bar2, text="", bg=C["bg"], fg=C["muted"], font=UI)
        self.lbl_dirty.grid(row=0, column=7, sticky="e")

        ttk.Separator(self.root).pack(fill=tk.X, padx=16)

    def _tabs(self):
        self.nb = ttk.Notebook(self.root, padding=10)
        self.nb.pack(fill=tk.BOTH, expand=True)

        self.tab_settings = ttk.Frame(self.nb)
        self.nb.add(self.tab_settings, text="Settings")
        ui_settings.build_settings_tab(self.tab_settings, self)

        self.tab_controls = ttk.Frame(self.nb)
        self.nb.add(self.tab_controls, text="Controls")
        ui_controls.build_controls_tab(self.tab_controls, self)

        self.tab_summary = ttk.Frame(self.nb)
        self.nb.add(self.tab_summary, text="Summary")
        ui_summary.build_summary_tab(self.tab_summary, self)

        self.tab_output = ttk.Frame(self.nb)
        self.nb.add(self.tab_output, text="Output")
        ui_output.build_output_tab(self.tab_output, self)

    # ----------------------------------------------------------- ui helpers

    def _group(self, parent, title, note=None):
        wrap = tk.Frame(parent, bg=C["panel"], highlightthickness=1,
                        highlightbackground=C["line"], borderwidth=0)
        wrap.pack(fill=tk.X, pady=(0, 12))
        head = ttk.Frame(wrap, style="Panel.TFrame", padding=(14, 10, 14, 6))
        head.pack(fill=tk.X)
        ttk.Label(head, text=title.upper(), style="Head.TLabel").pack(side=tk.LEFT)
        if note:
            ttk.Label(head, text=note, style="Hint.TLabel").pack(side=tk.RIGHT)
        body = ttk.Frame(wrap, style="Panel.TFrame", padding=(14, 0, 14, 12))
        body.pack(fill=tk.X)
        return body

    def _row(self, parent, label, hint=None):
        r = ttk.Frame(parent, style="Panel.TFrame")
        r.pack(fill=tk.X, pady=4)
        left = ttk.Frame(r, style="Panel.TFrame")
        left.pack(side=tk.LEFT)
        ttk.Label(left, text=label, style="Panel.TLabel").pack(anchor="w")
        if hint:
            ttk.Label(left, text=hint, style="Hint.TLabel").pack(anchor="w")
        right = ttk.Frame(r, style="Panel.TFrame")
        right.pack(side=tk.RIGHT)
        return right

    def _entry(self, parent, var, width=34):
        e = tk.Entry(parent, textvariable=var, width=width,
                     bg=C["field"], fg=C["ink"], insertbackground=C["accent"],
                     relief=tk.FLAT, highlightthickness=1,
                     highlightbackground=C["line"], highlightcolor=C["accent"], font=MONO)
        e.bind("<KeyRelease>", lambda ev: self._changed())
        return e

    def _combo(self, parent, key, values, default, width=16):
        self.vars[key] = tk.StringVar(value=default)
        cb = ttk.Combobox(parent, textvariable=self.vars[key], state="readonly",
                          width=width, values=values)
        cb.pack()
        cb.bind("<<ComboboxSelected>>", lambda e: self._changed())
        return cb

    def _check(self, parent, key, label="On", default=True):
        self.vars[key] = tk.BooleanVar(value=default)
        ttk.Checkbutton(parent, text=label, variable=self.vars[key],
                        command=self._changed).pack()

    def _spin(self, parent, key, lo, hi, inc, default):
        self.vars[key] = tk.IntVar(value=default)
        sp = ttk.Spinbox(parent, from_=lo, to=hi, increment=inc,
                         textvariable=self.vars[key], width=8, command=self._changed)
        sp.pack()
        sp.bind("<KeyRelease>", lambda ev: self._changed())
        return sp

    # ------------------------------------------------------------- settings

    def _pending(self):
        s = dict(self.profile["data"].get("settings", {})) if self.profile else {}
        from engine import LANGS
        for key, var in self.vars.items():
            try:
                s[key] = var.get()
            except Exception:
                pass
        label = s.get("language", "auto")
        for code, text in LANGS:
            if text == label:
                s["language"] = code
                break
        return s

    def _changed(self):
        self.dirty = True
        self.lbl_dirty.configure(text="Unsaved changes - Save to keep them", fg=C["warn"])

    def _fill_settings(self):
        from engine import DEFAULTS, LANGS
        s = self.profile["data"].get("settings", {}) if self.profile else {}
        for key, var in self.vars.items():
            value = s.get(key, DEFAULTS.get(key))
            if key == "language":
                value = dict(LANGS).get(value, "Console default")
            try:
                var.set(value)
            except Exception:
                var.set(DEFAULTS.get(key))
        self.dirty = False
        self.lbl_dirty.configure(text="All changes saved", fg=C["dim"])

    def _browse_patches(self):
        p = filedialog.askopenfilename(title="Patches file",
                                       filetypes=[("Patches", "*.pnach *.txt"), ("All files", "*.*")])
        if p:
            self.vars["patches"].set(p)
            self._changed()

    def _browse_iso(self):
        DISCS_DIR.mkdir(parents=True, exist_ok=True)
        p = filedialog.askopenfilename(title="Source disc image",
                                       initialdir=str(DISCS_DIR),
                                       filetypes=[("Disc images", "*.iso *.bin *.cue *.img *.chd *.cso *.7z *.zip"), ("All files", "*.*")])
        if p:
            self.vars["source_iso"].set(p)
            self._changed()

    def save_settings(self):
        if self.profile is None:
            return
        data = dict(self.profile["data"])
        data["settings"] = self._pending()
        try:
            write_profile(self.profile["path"], data)
            self.profile["data"] = data
        except Exception as e:
            messagebox.showerror("Save", str(e))
            return
        self.dirty = False
        self.lbl_dirty.configure(text="Saved - applies on next start", fg=C["good"])
        self.runner = Runner(self.engine, self.profile)
        self._apply_button_states()

    def revert_settings(self):
        self._fill_settings()

    def reset_settings(self):
        from engine import DEFAULTS
        if not messagebox.askyesno("Reset", "Restore the default settings for this game?"):
            return
        for key, var in self.vars.items():
            if key == "source_iso":
                continue
            value = DEFAULTS.get(key)
            if key == "language":
                value = "Console default"
            try:
                var.set(value)
            except Exception:
                pass
        self._changed()

    # ------------------------------------------------------------- controls

    def _render_keys(self):
        ui_controls.render_keys(self.keys_holder, self.key_items, self.var_keyfilter,
                                self.key_vars, self.key_pending, self.lbl_keys_count)

    def load_keys(self):
        ui_controls.load_keys(self.runner, self.lbl_keys_path, self.lbl_keys,
                              self.key_items, self.key_lines, self.key_vars,
                              self.key_pending, self._render_keys)

    def save_keys(self):
        ui_controls.save_keys(self.runner, self.key_items, self.key_lines,
                              self.key_vars, self.key_pending, self.load_keys, self.lbl_keys)

    def open_keys_external(self):
        ui_controls.open_keys_external(self.runner)

    # -------------------------------------------------------- add / remove

    def _reload_profiles(self, select=None):
        self.profiles = load_profiles()
        titles = [p["title"] for p in self.profiles]
        self.cmb["values"] = titles
        if select and select in titles:
            self.var_profile.set(select)
        if self.var_profile.get() not in titles:
            self.var_profile.set(titles[0] if titles else "")
        self._refresh_profile()

    def do_add_game(self):
        dialogs.dialog_add_game(self.root, self.engine, lambda title: self._reload_profiles(title))

    def do_remove_game(self):
        dialogs.dialog_remove_game(self.root, self.profile, self.engine, self._reload_profiles)

    # -------------------------------------------------------------- profile

    def _refresh_profile(self):
        title = self.var_profile.get()
        self.profile = next((p for p in self.profiles if p["title"] == title), None)
        self.runner = None

        if self.engine is None or self.profile is None:
            self.lbl_state.config(text="no game added - press Add" if self.profile is None else "no engine",
                                  foreground=C["warn"] if self.profile is None else C["bad"])
            self.lbl_hint.config(text="")
            for b in (self.btn_setup, self.btn_build, self.btn_play):
                b.configure(state=tk.DISABLED)
            self.btn_stop.pack_forget()
            return

        self.runner = Runner(self.engine, self.profile)
        self._fill_settings()
        self.load_keys()
        self._apply_button_states()

        state, _ = self.runner.state()
        src = self.profile["data"].get("settings", {}).get("source_iso")
        if state == "needs-build" and not src:
            self.nb.select(TAB_SETTINGS)
            self.lbl_hint.config(text="Set your own disc image in the header, then press Build.",
                                 foreground=C["warn"])

    def _apply_button_states(self):
        if self.engine is None or self.runner is None or self.profile is None:
            return
        state, hint = self.runner.state()
        self.lbl_state.config(text="%s | %s" % (STATE_LABEL.get(state, state), self.profile["title"]),
                              foreground=STATE_COLOUR.get(state, C["muted"]))
        if hint:
            self.lbl_hint.config(text=hint, foreground=C["dim"])

        tc_ok, _ = self.engine.toolchain_ready()
        self.btn_setup.configure(state=tk.NORMAL if state in ("needs-toolchain", "needs-setup") else tk.DISABLED)

        src = self.profile["data"].get("settings", {}).get("source_iso")
        resolved = resolve_source_iso(src) if src else None
        self.btn_build.configure(state=tk.NORMAL if (tc_ok and src) else tk.DISABLED)
        self.btn_play.configure(state=tk.NORMAL if self.runner.can_play() else tk.DISABLED)

        if not src:
            self.lbl_iso.config(text="not set", fg=C["warn"])
        elif not resolved or not resolved.exists():
            self.lbl_iso.config(text="file missing", fg=C["bad"])
        else:
            self.lbl_iso.config(text="ok", fg=C["good"])

    # ------------------------------------------------------- inspect command

    def _command_text(self):
        if self.runner is None or self.profile is None:
            return "No profile selected."
        out = ["Play command"]
        try:
            out.append(subprocess.list2cmdline(self.runner.command()))
        except Exception as e:
            out.append("  not built yet: %s" % e)
        out += ["", "Working directory", str(self.engine.root), "",
                "Environment this profile sets"]
        env = self.runner.env_shown()
        if env:
            for k in sorted(env):
                out.append("  %s=%s" % (k, env[k]))
        else:
            out.append("  (none)")
        out += ["", "Build command"]
        try:
            out.append(subprocess.list2cmdline(self.runner.build_command()))
        except Exception as e:
            out.append("  not ready: %s" % e)
        if self.dirty:
            out += ["", "Unsaved settings are shown here; Play uses them only after Save."]
        return "\n".join(out)

    def do_inspect(self):
        if self._inspect is not None and self._inspect.winfo_exists():
            self._inspect.lift()
            return
        win = tk.Toplevel(self.root)
        win.title("Command")
        win.geometry("900x420")
        win.configure(bg=C["bg"])
        self._inspect = win
        from theme import dark_text
        txt = tk.Text(win, wrap=tk.NONE)
        dark_text(txt)
        txt.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        txt.insert(tk.END, self._command_text())
        txt.configure(state=tk.DISABLED)
        bar = ttk.Frame(win)
        bar.pack(fill=tk.X, padx=10, pady=(0, 10))
        button(bar, "Copy", lambda: self._copy(txt.get("1.0", tk.END)), "ghost").pack(side=tk.LEFT)
        button(bar, "Close", win.destroy, "ghost").pack(side=tk.RIGHT)

    def _copy(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.lbl_hint.config(text="command copied", foreground=C["good"])

    # ------------------------------------------------------------------ io

    def _emit(self, line):
        self.q.put(("log", line))

    def _emit_progress(self, line):
        if not ui_output.emit_progress(line, self.lbl_hint):
            return
        self._emit(line)

    def _append_log(self, line):
        ui_output.append_log(self.txt_log, line)

    def _drain(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self._append_log(payload)
                elif kind == "progress":
                    self.lbl_hint.config(text=payload, foreground=C["accent"])
                elif kind == "setup_step":
                    self._drain_setup(payload)
                elif kind == "done":
                    self._finished(payload)
        except queue.Empty:
            pass
        self.root.after(60, self._drain)

    def _set_busy(self, busy, play=False):
        self.busy = busy
        if busy:
            for b in (self.btn_setup, self.btn_build, self.btn_play):
                b.configure(state=tk.DISABLED)
            if play:
                self.btn_stop.pack(in_=self.stop_holder, side=tk.LEFT, padx=4)
            self.lbl_state.config(text="running", foreground=C["warn"])
        else:
            self.btn_stop.pack_forget()
            self._apply_button_states()

    # --------------------------------------------------------------- setup

    def do_setup(self):
        if self.busy or self.runner is None:
            return
        steps = self.runner.setup_steps()
        if not steps:
            messagebox.showerror("Setup", "The engine scripts are missing.")
            return
        names = "\n".join("  %d. %s" % (i + 1, s[0]) for i, s in enumerate(steps))
        if not messagebox.askyesno(
                "Setup toolchain",
                "Downloads a few hundred MB over the network and takes about 1 GB of disk "
                "once unpacked. No administrator rights. Network required.\n\n"
                "If the tools are already present, Setup skips them and only fills the gaps.\n\n"
                "Steps:\n%s\n\nContinue?" % names):
            return
        self.txt_log.delete("1.0", tk.END)
        self.nb.select(TAB_OUTPUT)
        self._set_busy(True)
        self._setup_index = 0
        self._run_setup_step(steps)

    def _run_setup_step(self, steps):
        if self._setup_index >= len(steps):
            self.q.put(("done", {"kind": "setup", "code": 0}))
            return
        idx = self._setup_index
        label, cmd, cwd, env = steps[idx]
        self._emit("")
        self._emit("=== %d/%d: %s ===" % (idx + 1, len(steps), label))
        if cmd is None:
            self._emit("  skipped: the script is not present")
            self._setup_index = idx + 1
            self._run_setup_step(steps)
            return
        self._emit("$ " + subprocess.list2cmdline(cmd))

        def work():
            code = -1
            try:
                code = run_streaming(cmd, cwd, self._emit_progress, env=env)
            except Exception as e:
                self._emit("setup error: %s" % e)
            self.q.put(("setup_step", {"code": code, "index": idx,
                                       "steps": steps, "label": label}))

        threading.Thread(target=work, daemon=True).start()

    def _drain_setup(self, payload):
        code = payload["code"]
        if code != 0:
            self._emit("%s exited with %s" % (payload["label"], code))
            self._set_busy(False)
            self.lbl_state.config(text="setup failed", foreground=C["bad"])
            self.lbl_hint.config(text="Read the Output tab. The engine needs the toolchain before Build.")
            self._apply_button_states()
            return
        self._emit("%s finished" % payload["label"])
        self._setup_index = payload["index"] + 1
        self._run_setup_step(payload["steps"])

    # --------------------------------------------------------------- build

    def do_build(self):
        if self.busy or self.runner is None:
            return
        tc_ok, missing = self.engine.toolchain_ready()
        if not tc_ok:
            messagebox.showerror("Build", "Toolchain incomplete: %s.\nRun Setup toolchain first." % ", ".join(missing))
            return
        if self.dirty and not messagebox.askyesno("Unsaved", "Settings are not saved. Build anyway?"):
            return
        try:
            cmd = self.runner.build_command()
        except Exception as e:
            messagebox.showerror("Build", str(e))
            return
        if not messagebox.askyesno("Build", "Run the engine's port.ps1?\nThis extracts your disc, translates the code and compiles the runner. It can take many minutes."):
            return
        self.txt_log.delete("1.0", tk.END)
        self.nb.select(TAB_OUTPUT)
        self._set_busy(True)
        self._emit("$ " + subprocess.list2cmdline(cmd))
        cwd = self.engine.root
        env = self.runner.build_env()

        def work():
            code = -1
            try:
                code = run_streaming(cmd, cwd, self._emit, env=env)
            except Exception as e:
                self._emit("build error: %s" % e)
            self.q.put(("done", {"kind": "build", "code": code}))

        threading.Thread(target=work, daemon=True).start()

    # ---------------------------------------------------------------- play

    def do_play(self):
        if self.busy or self.runner is None:
            return
        block = self.runner.play_block_reason()
        if block:
            messagebox.showinfo("Play", block)
            return
        if self.dirty:
            answer = messagebox.askyesnocancel(
                "Unsaved settings",
                "Save the settings before starting?\nYes = save and play, No = play with the saved profile.")
            if answer is None:
                return
            if answer:
                self.save_settings()
        self.txt_log.delete("1.0", tk.END)
        self.txt_sum.delete("1.0", tk.END)
        self.nb.select(TAB_OUTPUT)
        self._set_busy(True, play=True)
        self._emit("$ " + subprocess.list2cmdline(self.runner.command()))
        r = self.runner

        def work():
            code = -1
            try:
                r.start(self._emit)
                code = r.wait()
            except Exception as e:
                self._emit("play error: %s" % e)
            self.q.put(("done", {"kind": "play", "code": code}))

        threading.Thread(target=work, daemon=True).start()

    def do_stop(self):
        if self.runner is None or not self.runner.running():
            return
        if not messagebox.askyesno("Stop", "Kill the game process?\nThe last seconds of a save can be lost.\nClosing the game window is safer."):
            return
        self._emit("stop requested")
        threading.Thread(target=self.runner.stop, daemon=True).start()

    def do_open_log(self):
        ui_summary.do_open_log(self.runner)

    # ------------------------------------------------------------- finished

    def _finished(self, info):
        self._set_busy(False)
        if info["kind"] == "setup":
            self._emit("setup complete")
            self._refresh_profile()
            self.nb.select(TAB_SETTINGS)
            return
        if info["kind"] == "build":
            self._emit("build exit: %s" % info["code"])
            ok = info["code"] == 0
            self.lbl_state.config(text="build finished" if ok else "build failed",
                                  foreground=C["good"] if ok else C["bad"])
            self._refresh_profile()
            self.nb.select(TAB_SETTINGS)
            return

        self._emit("play exit: %s" % info["code"])
        ui_summary.show_summary(self.txt_sum, self.lbl_sum_log, self.runner)
        self.nb.select(TAB_SUMMARY)
        status = self.runner.summary().get("status", "?") if self.runner else "?"
        self.lbl_state.config(text=status, foreground={"OK": C["good"], "Warning": C["warn"],
                                                       "Failed": C["bad"]}.get(status, C["muted"]))

    def _close(self):
        if self.runner is not None and self.runner.running():
            if not messagebox.askyesno("Quit", "The game is running. Stop it and quit?"):
                return
            self.runner.stop()
        if self.dirty and not messagebox.askyesno("Quit", "Settings are not saved. Quit anyway?"):
            return
        self._save_geometry()
        self.root.destroy()


def main():
    global _MUTEX
    if sys.platform == "win32":
        k = ctypes.windll.kernel32
        _MUTEX = k.CreateMutexW(None, False, "JollyBaron.PS2Recomp.SingleInstance")
        if k.GetLastError() == 183:
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror("JB PS2Recomp", "Launcher is already running.")
            r.destroy()
            sys.exit(0)

    import traceback as _tb
    try:
        root = tk.Tk()
        App(root)
        root.mainloop()
    except Exception:
        _msg = _tb.format_exc()
        try:
            with open(BASE_DIR / "launcher_error.log", "w", encoding="utf-8") as _f:
                _f.write(_msg)
        except Exception:
            pass
        try:
            if sys.stderr and not sys.stderr.closed:
                sys.stderr.write(_msg)
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()