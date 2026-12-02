"""JB PS2Recomp - Settings tab UI."""

import tkinter as tk
from tkinter import ttk, filedialog

from theme import C, UI, MONO, button, segmented, Scroll
from engine import LANGS, DEFAULTS


def build_settings_tab(tab, app):
    outer = ttk.Frame(tab)
    outer.pack(fill=tk.BOTH, expand=True)
    sc = Scroll(outer)
    sc.pack(fill=tk.BOTH, expand=True)
    page = sc.body

    _group_video(page, app)
    _group_performance(page, app)
    _group_live(page, app)
    _group_build(page, app)
    _group_system(page, app)


def _group_video(page, app):
    g = app._group(page, "Video", "applies on next start")
    r = app._row(g, "Window resolution", "scale times the console base (640x448 NTSC / 640x512 PAL); 3x needs a strong GPU")
    app._spin(r, "scale", 1, 8, 1, 3)
    r = app._row(g, "Window mode", "F11 switches while the game runs")
    segmented(r, app.vars.setdefault("fullscreen", tk.BooleanVar(value=False)),
              [("Windowed", False), ("Fullscreen", True)], app._changed).pack()
    r = app._row(g, "GPU backend")
    app._combo(r, "backend", ("auto", "dx12", "vulkan"), "auto")
    r = app._row(g, "DX12 shader compiler", "used only with the dx12 backend")
    app._combo(r, "shader", ("dxc", "fxc"), "dxc")
    r = app._row(g, "Widescreen flag", "tells the game the TV is 16:9; most games also need a patch")
    app._check(r, "widescreen", "16:9", default=False)
    r = app._row(g, "Patches file", "Patch file (.pnach or patches.txt)")
    row = ttk.Frame(r, style="Panel.TFrame")
    row.pack()
    app.vars["patches"] = tk.StringVar(value="")
    app._entry(row, app.vars["patches"]).pack(side=tk.LEFT, padx=(0, 6))
    button(row, "Browse", lambda: app._browse_patches(), "ghost").pack(side=tk.LEFT)


def _group_performance(page, app):
    g = app._group(page, "Performance")
    for key, label, hint, default in (
        ("spin_skip", "Skip spin-wait loops", "off is more faithful, much slower", True),
        ("vif_defer", "Defer VIF program start", "starts a vector program at MSCAL as the console does", True),
        ("one_thread", "Single thread", "puts emulation, VU1 and GS back on one thread", False),
        ("audio_stretch", "Audio stretch", "keeps pitch when the game runs slower than real time", True),
    ):
        r = app._row(g, label, hint)
        app._check(r, key, "On", default)


def _group_live(page, app):
    g = app._group(page, "Live recompilation", "code the build does not have")
    r = app._row(g, "Background translation", "off keeps compilers from stealing CPU while the game runs")
    app._check(r, "live_bg", "On", default=False)
    r = app._row(g, "Optimization level", "level of the libraries the runner builds")
    app._combo(r, "live_opt", ("-O0", "-O1", "-O2", "-O3"), "-O1", width=10)
    r = app._row(g, "First-pass level", "the build the game waits for; off waits for the normal level")
    app._combo(r, "live_quick", ("-O0", "-O1", "off"), "-O0", width=10)
    r = app._row(g, "Compiler jobs", "0 lets the runner choose from the CPU count")
    app._spin(r, "live_jobs", 0, 32, 1, 0)
    for key, label, hint in (
        ("vu_interpret", "VU1 in the interpreter", "diagnostic: ignores compiled vector programs"),
        ("vu0_interpret", "VU0 in the interpreter", "diagnostic: ignores compiled VU0 programs"),
    ):
        r = app._row(g, label, hint)
        app._check(r, key, "On", default=False)


def _group_build(page, app):
    g = app._group(page, "Build", "how long the first build spends looking")
    r = app._row(g, "Exploring runs", "off builds fast but leaves more code for live translation")
    app._check(r, "build_explore", "On", default=True)
    r = app._row(g, "Frames per run", "how long each exploring run lasts")
    app._spin(r, "build_frames", 0, 100000, 600, 3600)
    r = app._row(g, "Runs at most", "how many exploring passes port.sh may make")
    app._spin(r, "build_rounds", 0, 64, 1, 8)
    note = ttk.Frame(g, style="Panel.TFrame")
    note.pack(fill=tk.X, pady=(6, 0))
    ttk.Label(note, text="Less exploring means a faster build and more pauses in game. The Summary counts those pauses.",
              style="Hint.TLabel").pack(anchor="w")


def _group_system(page, app):
    g = app._group(page, "System")
    r = app._row(g, "Console language", "what the game reads from the console settings")
    app._combo(r, "language", [label for _, label in LANGS], "Console default", width=22)