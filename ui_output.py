"""JB PS2Recomp - Output tab UI."""

import os
import re
import tkinter as tk
from tkinter import ttk

from theme import C, dark_text, button


def build_output_tab(tab, app):
    bar = ttk.Frame(tab)
    bar.pack(side=tk.TOP, fill=tk.X)
    button(bar, "Open logs", lambda: open_logs(app), "ghost").pack(side=tk.LEFT, padx=(0, 6))
    app.txt_log = tk.Text(tab, wrap=tk.NONE)
    dark_text(app.txt_log)
    sb = ttk.Scrollbar(tab, orient=tk.VERTICAL, command=app.txt_log.yview)
    app.txt_log.configure(yscrollcommand=sb.set)
    app.txt_log.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    sb.pack(side=tk.RIGHT, fill=tk.Y)

    for tag, color in (("good", C["good"]), ("warn", C["warn"]), ("bad", C["bad"]),
                       ("dim", C["muted"]), ("key", C["accent"])):
        app.txt_log.tag_configure(tag, foreground=color)


def append_log(txt_log, line):
    low = line.lower()
    tag = None
    if "error" in low or "cannot" in low or "[crash]" in low or "missing code" in low:
        tag = "bad"
    elif "the game waits" in low or "could not use" in low:
        tag = "warn"
    elif "was placed" in low or "switched in" in low:
        tag = "good"
    elif line.startswith("["):
        tag = "dim"
    txt_log.insert(tk.END, line + "\n", tag)
    txt_log.see(tk.END)


def emit_progress(line, lbl_hint):
    m = re.match(r"@app download (\d+) (\d+)", line)
    if m:
        done, total = int(m.group(1)), int(m.group(2))
        pct = (100.0 * done / total) if total else 0.0
        lbl_hint.config(text="%.0f%% of %.1f MB" % (pct, total / 1048576.0), foreground=C["accent"])
        return False
    return True


def open_logs(app):
    if app.runner is None:
        return
    p = app.runner.paths().get("logs")
    if not p:
        return
    s = str(p)
    if os.path.isdir(s):
        os.startfile(s)
        return
    append_log(app.txt_log, "[logs] folder not created yet: " + s)