"""JB PS2Recomp - modal dialogs (Add game, Remove game)."""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path

from theme import C, UI, MONO, button
from engine import valid_slug, profile_path, new_profile_data, write_profile, DISCS_DIR, BASE_DIR, resolve_source_iso
import shutil


def dialog_add_game(parent, engine, reload_callback):
    win = tk.Toplevel(parent)
    win.title("Add game")
    win.configure(bg=C["bg"])
    win.transient(parent)
    win.resizable(False, False)
    win.update_idletasks()
    pw, ph = parent.winfo_width(), parent.winfo_height()
    px, py = parent.winfo_x(), parent.winfo_y()
    ww, wh = 560, 250
    win.geometry("%dx%d+%d+%d" % (ww, wh, px + (pw - ww) // 2, py + (ph - wh) // 2))
    win.grab_set()

    lbl = dict(bg=C["bg"], fg=C["ink"], font=UI, anchor="w")
    ent = dict(bg=C["field"], fg=C["ink"], insertbackground=C["accent"],
               relief=tk.FLAT, highlightthickness=1,
               highlightbackground=C["line"], highlightcolor=C["accent"],
               font=MONO, width=40)

    v_name = tk.StringVar(win)
    v_title = tk.StringVar(win)
    v_iso = tk.StringVar(win)
    v_info = tk.StringVar(win, value="")

    tk.Label(win, text="Folder name (slug)", **lbl).grid(row=0, column=0, sticky="w", padx=14, pady=(14, 4))
    tk.Entry(win, textvariable=v_name, **ent).grid(row=0, column=1, columnspan=2, sticky="ew", padx=(8, 14), pady=(14, 4))
    tk.Label(win, text="Display title", **lbl).grid(row=1, column=0, sticky="w", padx=14, pady=4)
    tk.Entry(win, textvariable=v_title, **ent).grid(row=1, column=1, columnspan=2, sticky="ew", padx=(8, 14), pady=4)
    tk.Label(win, text="Disc image (put images in discs/)", **lbl).grid(row=2, column=0, sticky="w", padx=14, pady=4)
    tk.Entry(win, textvariable=v_iso, **ent).grid(row=2, column=1, sticky="ew", padx=(8, 6), pady=4)
    button(win, "Browse", lambda: _pick_iso(win, v_iso), "ghost").grid(row=2, column=2, padx=(0, 14), pady=4)
    tk.Label(win, textvariable=v_info, bg=C["bg"], fg=C["dim"],
             font=("Segoe UI", 8), anchor="w", wraplength=420,
             justify=tk.LEFT).grid(row=3, column=1, columnspan=2, sticky="w", padx=8, pady=(2, 4))

    def sanitize(text):
        import re
        s = re.sub(r"[^A-Za-z0-9._-]", "_", (text or "").strip())
        s = s.lstrip(".")
        return "" if s in ("", ".") else s

    state = {"auto": True, "filling": False}

    def probe(*_):
        s = v_name.get().strip()
        if not s:
            t = v_title.get().strip()
            if t and not sanitize(t):
                v_info.set("title has no letters port.sh accepts; type a folder name yourself")
            else:
                v_info.set(" ")
            return
        ok, why = valid_slug(s)
        if not ok:
            v_info.set("bad name: %s" % why)
            return
        if profile_path(s).exists():
            v_info.set("a profile named %s already exists" % s)
            return
        if engine and engine.game_dir(s).exists():
            v_info.set("working data games/%s already exists; Build will reuse it" % s)
            return
        v_info.set("ok: games/%s, build/native-%s" % (s, s))

    def on_title(*_):
        if state["auto"]:
            state["filling"] = True
            v_name.set(sanitize(v_title.get()))
            state["filling"] = False
        probe()

    def on_slug(*_):
        if state["filling"]:
            return
        state["auto"] = False
        probe()

    v_title.trace_add("write", on_title)
    v_name.trace_add("write", on_slug)
    probe()

    def ok():
        s = v_name.get().strip()
        good, why = valid_slug(s)
        if not good:
            messagebox.showwarning("Add game", "Folder name: %s" % why, parent=win)
            return
        if profile_path(s).exists():
            messagebox.showwarning("Add game", "A profile named %s already exists." % s, parent=win)
            return
        if engine and engine.game_dir(s).exists():
            if not messagebox.askyesno("Add game",
                                       "games/%s already holds working data.\nReuse it for this new profile?" % s,
                                       parent=win):
                return
        title = v_title.get().strip() or s
        iso = v_iso.get().strip()
        if iso:
            iso_path = Path(iso)
            if not iso_path.exists():
                if not messagebox.askyesno("Add game", "The disc image does not exist yet:\n%s\nAdd anyway?" % iso, parent=win):
                    return
            else:
                try:
                    iso_path.relative_to(DISCS_DIR)
                    already_in = True
                except ValueError:
                    already_in = False
                if not already_in:
                    target = DISCS_DIR / iso_path.name
                    if target.exists():
                        messagebox.showerror("Add game", "A file named '%s' already exists in discs/" % iso_path.name, parent=win)
                        return
                    choice = messagebox.askyesnocancel(
                        "Add game",
                        "Import the disc image into discs/?\n\nYes = Copy\nNo = Move\nCancel = don't import",
                        parent=win)
                    if choice is None:
                        return
                    DISCS_DIR.mkdir(parents=True, exist_ok=True)
                    if choice:
                        shutil.copy2(str(iso_path), str(target))
                    else:
                        shutil.move(str(iso_path), str(target))
                    iso = str(target.relative_to(BASE_DIR))
        write_profile(profile_path(s), new_profile_data(s, title, iso))
        win.destroy()
        reload_callback(title)

    button(win, "Add", ok, "primary").grid(row=4, column=1, columnspan=2, sticky="e", padx=14, pady=(4, 14))
    win.columnconfigure(1, weight=1)


def _pick_iso(parent, var):
    DISCS_DIR.mkdir(parents=True, exist_ok=True)
    p = filedialog.askopenfilename(title="Source disc image", parent=parent,
                                   initialdir=str(DISCS_DIR),
                                   filetypes=[("Disc images", "*.iso *.bin *.cue *.img *.chd *.cso *.7z *.zip"), ("All files", "*.*")])
    if p:
        var.set(p)


def dialog_remove_game(parent, profile, engine, reload_callback):
    if profile is None:
        return
    s = profile["slug"]
    gd = engine.game_dir(s) if engine else None
    bd = engine.build_dir(s) if engine else None
    msg = "Delete profile '%s'?\nThe JSON file is removed; working data is untouched." % profile["title"]
    if gd and gd.exists():
        msg += "\n\nLeft on disk (delete yourself if you want the space):\n  %s\n  %s" % (gd, bd)
    if not messagebox.askyesno("Remove game", msg):
        return
    from engine import delete_profile
    delete_profile(profile["path"])
    reload_callback()