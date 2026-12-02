"""JB PS2Recomp - Controls tab UI."""

import os
import shutil
import tkinter as tk
from tkinter import ttk, messagebox

from theme import C, UI, MONO, button, Scroll


def build_controls_tab(tab, app):
    outer = ttk.Frame(tab)
    outer.pack(fill=tk.BOTH, expand=True)

    top = tk.Frame(outer, bg=C["panel"], highlightthickness=1,
                   highlightbackground=C["line"], borderwidth=0)
    top.pack(fill=tk.X, pady=(0, 10))

    line1 = ttk.Frame(top, style="Panel.TFrame", padding=(14, 10, 14, 4))
    line1.pack(fill=tk.X)
    ttk.Label(line1, text="KEYBOARD AND MOUSE", style="Gold.TLabel").pack(side=tk.LEFT)
    app.lbl_keys_path = ttk.Label(line1, text="", style="Hint.TLabel")
    app.lbl_keys_path.pack(side=tk.RIGHT)

    line2 = ttk.Frame(top, style="Panel.TFrame", padding=(14, 0, 14, 10))
    line2.pack(fill=tk.X)
    ttk.Label(line2, text="F1 in game shows the key card. A game controller is mapped by SDL automatically and is not in keys.ini.",
              style="Hint.TLabel").pack(side=tk.LEFT)

    line3 = ttk.Frame(top, style="Panel.TFrame", padding=(14, 0, 14, 12))
    line3.pack(fill=tk.X)
    ttk.Label(line3, text="Filter", style="Panel.TLabel").pack(side=tk.LEFT)
    app.var_keyfilter = tk.StringVar()
    e = tk.Entry(line3, textvariable=app.var_keyfilter, width=28,
                 bg=C["field"], fg=C["ink"], insertbackground=C["accent"],
                 relief=tk.FLAT, highlightthickness=1,
                 highlightbackground=C["line"], highlightcolor=C["accent"], font=MONO)
    e.pack(side=tk.LEFT, padx=8)
    e.bind("<KeyRelease>", lambda ev: app._render_keys())
    button(line3, "Clear", lambda: (app.var_keyfilter.set(""), app._render_keys()), "ghost").pack(side=tk.LEFT)
    app.lbl_keys_count = tk.Label(line3, text="", bg=C["panel"], fg=C["dim"], font=("Segoe UI", 8))
    app.lbl_keys_count.pack(side=tk.RIGHT)

    mid = ttk.Frame(outer)
    mid.pack(fill=tk.BOTH, expand=True)
    sc = Scroll(mid)
    sc.pack(fill=tk.BOTH, expand=True)
    app.keys_holder = sc.body

    foot = tk.Frame(outer, bg=C["bg"])
    foot.pack(fill=tk.X, pady=(10, 4))
    button(foot, "Save keys.ini", app.save_keys, "primary").pack(side=tk.LEFT, padx=(0, 6))
    button(foot, "Reload", app.load_keys, "ghost").pack(side=tk.LEFT, padx=6)
    button(foot, "Open in editor", app.open_keys_external, "ghost").pack(side=tk.LEFT, padx=6)
    app.lbl_keys = tk.Label(foot, text="", bg=C["bg"], fg=C["dim"], font=("Segoe UI", 8))
    app.lbl_keys.pack(side=tk.RIGHT)


def parse_keys(lines):
    items = []
    section = ""
    for idx, line in enumerate(lines):
        t = line.strip()
        if not t or t.startswith(("#", ";")):
            continue
        if t.startswith("[") and t.endswith("]"):
            section = t[1:-1]
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        items.append((idx, section, key.strip(), value.strip()))
    return items


def render_keys(holder, items, var_keyfilter, key_vars, key_pending, lbl_keys_count):
    for w in holder.winfo_children():
        w.destroy()
    needle = var_keyfilter.get().strip().lower() if var_keyfilter else ""
    shown_section = None
    shown = 0
    for idx, section, key, value in items:
        if needle and needle not in key.lower() and needle not in value.lower() and needle not in section.lower():
            continue
        if section != shown_section:
            shown_section = section
            header = tk.Frame(holder, bg=C["bg"])
            header.pack(fill=tk.X, pady=(10 if shown else 0, 4))
            tk.Label(header, text=(section.upper() if section else "GENERAL"),
                     bg=C["bg"], fg=C["accent"], font=UI).pack(side=tk.LEFT)
            tk.Frame(header, bg=C["line"], height=1).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=10)
        row = tk.Frame(holder, bg=C["panel"], highlightthickness=1,
                       highlightbackground=C["line"], borderwidth=0)
        row.pack(fill=tk.X, pady=2)
        inner = tk.Frame(row, bg=C["panel"])
        inner.pack(fill=tk.X, padx=12, pady=5)
        tk.Label(inner, text=key, bg=C["panel"], fg=C["ink"], font=UI,
                 width=32, anchor="w").pack(side=tk.LEFT)
        current = key_pending.get(idx, value)
        var = key_vars.get(idx)
        if var is None:
            var = tk.StringVar(value=current)
            key_vars[idx] = var
        else:
            var.set(current)
        entry = tk.Entry(inner, textvariable=var, width=30,
                         bg=C["field"], fg=C["ink"], insertbackground=C["accent"],
                         relief=tk.FLAT, highlightthickness=1,
                         highlightbackground=C["line"], highlightcolor=C["accent"], font=MONO)
        entry.pack(side=tk.LEFT, padx=(0, 10))

        def mark(_e=None, i=idx, v=var):
            key_pending[i] = v.get()

        entry.bind("<KeyRelease>", mark)
        tk.Label(inner, text="was: %s" % value, bg=C["panel"], fg=C["dim"],
                 font=("Segoe UI", 8)).pack(side=tk.LEFT)
        shown += 1
    if shown == 0:
        tk.Label(holder, text="Nothing matches the filter." if needle else "No bindings found.",
                 bg=C["bg"], fg=C["dim"], font=UI).pack(anchor="w", pady=12)
    if lbl_keys_count:
        lbl_keys_count.configure(text="%d of %d bindings" % (shown, len(items)))


def load_keys(runner, lbl_keys_path, lbl_keys, items_out, lines_out, key_vars_out, key_pending_out, render_callback):
    lines_out.clear()
    items_out.clear()
    key_vars_out.clear()
    key_pending_out.clear()
    if runner is None:
        return
    path = runner.paths()["keys"]
    lbl_keys_path.configure(text=str(path))
    if not path.exists():
        lbl_keys.configure(text="keys.ini not created yet - start the game once", fg=C["warn"])
        render_callback()
        return
    try:
        lines_out.extend(path.read_text(encoding="utf-8", errors="replace").splitlines())
    except Exception as e:
        lbl_keys.configure(text=str(e), fg=C["bad"])
        render_callback()
        return
    items_out.extend(parse_keys(lines_out))
    render_callback()
    lbl_keys.configure(text="%d bindings loaded" % len(items_out), fg=C["dim"])


def save_keys(runner, items, lines, key_vars, key_pending, load_callback, lbl_keys):
    if runner is None or not items:
        return
    path = runner.paths()["keys"]
    try:
        new_lines = list(lines)
        changed = 0
        for idx, section, key, value in items:
            var = key_vars.get(idx)
            new_value = var.get().strip() if var is not None else key_pending.get(idx, value)
            left = new_lines[idx].split("=", 1)[0]
            new_line = "%s= %s" % (left, new_value)
            if new_line != new_lines[idx]:
                changed += 1
            new_lines[idx] = new_line
        if changed == 0:
            lbl_keys.configure(text="nothing changed", fg=C["dim"])
            return
        shutil.copy2(path, path.with_suffix(".ini.bak"))
        path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    except Exception as e:
        messagebox.showerror("keys.ini", str(e))
        return
    load_callback()
    lbl_keys.configure(text="saved %d bindings | backup keys.ini.bak" % changed, fg=C["good"])


def open_keys_external(runner):
    if runner is None:
        return
    path = runner.paths()["keys"]
    if not path.exists():
        messagebox.showinfo("keys.ini", "Not created yet. Start the game once.")
        return
    try:
        os.startfile(str(path))
    except Exception as e:
        messagebox.showerror("keys.ini", str(e))