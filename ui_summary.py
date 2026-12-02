"""JB PS2Recomp - Summary tab UI."""

import os
import tkinter as tk
from tkinter import ttk, messagebox

from theme import C, button, dark_text


def build_summary_tab(tab, app):
    app.txt_sum = tk.Text(tab, wrap=tk.WORD)
    dark_text(app.txt_sum)
    app.txt_sum.pack(fill=tk.BOTH, expand=True)
    sum_foot = ttk.Frame(tab)
    sum_foot.pack(fill=tk.X, pady=(6, 0))
    button(sum_foot, "Open log", app.do_open_log, "ghost").pack(side=tk.LEFT)
    app.lbl_sum_log = tk.Label(sum_foot, text="", bg=C["bg"], fg=C["dim"],
                               font=("Segoe UI", 8), anchor="w")
    app.lbl_sum_log.pack(side=tk.LEFT, padx=8)

    for tag, color in (("good", C["good"]), ("warn", C["warn"]), ("bad", C["bad"]),
                       ("dim", C["muted"]), ("key", C["accent"])):
        app.txt_sum.tag_configure(tag, foreground=color)


def show_summary(txt_sum, lbl_sum_log, runner):
    s = runner.summary() if runner else {"status": "No Log"}
    status = s.get("status", "?")
    tag = {"OK": "good", "Warning": "warn", "Failed": "bad"}.get(status, "dim")

    txt_sum.delete("1.0", tk.END)
    txt_sum.insert(tk.END, "  %s  \n\n" % status.upper(), tag)
    for key, label in (
        ("frames", "Frames"), ("stops", "Live translation stops"),
        ("batches", "Program batches"), ("pauses", "Build pauses"),
        ("max_pause", "Longest pause (s)"), ("placed", "Static modules placed"),
        ("silence", "Audio silence (s)"), ("sound", "Sound played (s)"),
        ("wall", "Wall time (s)"), ("pace", "Refreshes per new picture"),
    ):
        if key in s:
            value = s[key]
            mark = "dim"
            if key in ("stops", "batches", "pauses") and value:
                mark = "warn"
            if key == "placed" and value:
                mark = "good"
            txt_sum.insert(tk.END, "%-28s" % (label + ":"), "dim")
            txt_sum.insert(tk.END, "%s\n" % value, mark)
    txt_sum.insert(tk.END, "\nLog\n", "key")
    txt_sum.insert(tk.END, str(s.get("log")), "dim")
    lbl_sum_log.config(text=str(s.get("log")))


def do_open_log(runner):
    if runner is None:
        return
    p = runner.latest_log()
    if p is None:
        messagebox.showinfo("Log", "No engine log yet.")
        return
    try:
        os.startfile(str(p))
    except Exception as e:
        messagebox.showerror("Log", str(e))