"""
JB PS2Recomp - everything the launcher knows that is not a widget.

Paths, engine states, game profiles, the portable toolchain, build and setup
commands, the running process and the log summary. No tkinter here: the window
paints, this decides what exists and what is missing, so a fresh machine
reports "no toolchain" instead of raising.

Two runtimes, two jobs, never mixed:
  engine/tools/portable/python  the build Python, no tkinter, must stay that way
  runtime/python                the launcher Python, with tkinter, private
The launcher must not need clang; the build must not need a GUI.

Profiles are plain dicts, like the PS4 launcher: {"slug","title","path","data"}.
data["name"] is the slug port.sh uses for games/<name>; data["title"] is display.
"""

import json
import os
import re
import subprocess
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PROFILES_DIR = BASE_DIR / "profiles"
DISCS_DIR = BASE_DIR / "discs"

# port.sh turns the name into folder names it deletes and rebuilds
# (games/<name>/patched, build/native-<name>), so the slug is a filesystem
# safety rule, not cosmetics. Mirrored exactly from port.sh:42-43:
#   [[ "$name" =~ ^[A-Za-z0-9._-]+$ ]] || [[ "$name" == .* ]]
# No rule added, none dropped: more would reject a buildable name, less would
# accept one port.sh refuses later, which is worse.
_SLUG_RE = re.compile(r"[A-Za-z0-9._-]+")


def valid_slug(name):
    """(ok, why). Empty is ok=False with a plain message."""
    s = (name or "").strip()
    if not s:
        return False, "name is empty"
    if s.startswith("."):
        return False, "name must not start with a dot"
    if not _SLUG_RE.fullmatch(s):
        return False, "letters, digits, . _ and - only"
    return True, ""


def slug(name):
    """Filesystem-safe stem for a profile file. Falls back to 'game'."""
    s = re.sub(r"[^A-Za-z0-9._-]", "_", (name or "").strip()).strip("._")
    return s or "game"


# The toolchain layout is fixed by scripts/portable.ps1. These are the probe
# files it checks, so the launcher asks the same questions it does.
# PATCH: removed mingit and busybox (PowerShell port does not need them).
TOOLCHAIN_PROBES = {
    "llvm-mingw": "bin/clang++.exe",
    "cmake": "bin/cmake.exe",
    "ninja": "ninja.exe",
    "python": "python.exe",
}

THIRD_PARTY_PROBES = {
    "wgpu-native": "lib/libwgpu_native.a",
    "sdl2": "lib/libSDL2.dll.a",
    "dxc": "dxcompiler.dll",
}

LANGS = [
    ("auto", "Console default"),
    ("ja", "Japanese"),
    ("en", "English"),
    ("fr", "French"),
    ("es", "Spanish"),
    ("de", "German"),
    ("it", "Italian"),
    ("nl", "Dutch"),
    ("pt", "Portuguese"),
]

# UI defaults for a new profile. The runner's own .get(key, fallback) stays
# conservative (scale 1, no scaling) on purpose: a hand-written profile missing
# a key behaves faithfully, while the UI offers 3x. Do not "fix" the mismatch.
DEFAULTS = {
    "scale": 3, "fullscreen": False, "backend": "auto", "shader": "dxc",
    "widescreen": False, "patches": "", "spin_skip": True, "vif_defer": True,
    "one_thread": False, "audio_stretch": True, "live_bg": False,
    "live_opt": "-O1", "live_quick": "-O0", "live_jobs": 0,
    "vu_interpret": False, "vu0_interpret": False, "language": "auto",
    "source_iso": "",
    "build_explore": True, "build_frames": 3600, "build_rounds": 8,
}


class Engine:
    """One engine root: the recompilation engine. One per launcher install.

    engine.json is optional. With it, engine_root points at the engine root (absolute,
    or relative to engine.json's folder). Without it, ./engine beside the
    launcher is used, so a released zip works with no configuration at all.
    """

    def __init__(self, path=None):
        cfg = Path(path) if path is not None else BASE_DIR / "engine.json"
        if cfg.exists():
            with open(cfg, "r", encoding="utf-8") as f:
                data = json.load(f)
            if "engine_root" not in data:
                raise KeyError("engine.json has no engine_root")
            root = Path(data["engine_root"])
            if not root.is_absolute():
                root = (cfg.parent / root).resolve()
        else:
            root = BASE_DIR / "engine"
        if not root.exists():
            raise FileNotFoundError(
                "no engine: put the engine at %s, or point engine.json at it" % root)
        self.root = root.resolve()

    # ------------------------------------------------------------- layout

    def game_dir(self, name):
        # No existence check: a fresh install has no game folder until Build.
        return self.root / "games" / name

    def game_dir_exists(self, name):
        return self.game_dir(name).exists()

    def disc_folder(self, name):
        return self.game_dir(name) / "disc"

    def disc_iso(self, name):
        return self.game_dir(name) / "disc.iso"

    def elf_path(self, name, elf=None):
        if not elf:
            return None
        p = Path(elf)
        if p.is_absolute():
            return p.resolve()
        return (self.disc_folder(name) / elf).resolve()

    def build_dir(self, name):
        return self.root / "build" / ("native-" + name)

    def ps2run_exe(self, name):
        # None when not built yet, so callers ask "can I play?" instead of
        # catching an exception on a fresh machine.
        d = self.build_dir(name)
        exe = d / "ps2run.exe"
        if exe.exists():
            return exe.resolve()
        found = sorted(d.glob("ps2run*"))
        return found[0].resolve() if found else None

    def generated_dir(self, name):
        return self.root / "generated" / name

    def modules_dir(self, name):
        return self.game_dir(name) / "modules"

    def entries_txt(self, name):
        return self.game_dir(name) / "entries.txt"

    def logs_dir(self, name):
        return self.game_dir(name) / "logs"

    def ee_live_dir(self, name):
        return self.game_dir(name) / "ee-live"

    def memcard_path(self, name, memcard=None):
        if not memcard:
            memcard = name + ".ps2"
        p = Path(memcard)
        if p.is_absolute():
            return p.resolve()
        return (self.game_dir(name) / memcard).resolve()

    # ---------------------------------------------------------- toolchain

    def toolchain_dir(self):
        return self.root / "tools" / "portable"

    def toolchain_probe(self, name):
        return self.toolchain_dir() / name

    def toolchain_ready(self):
        missing = [n for n, rel in TOOLCHAIN_PROBES.items()
                   if not (self.toolchain_probe(n) / rel).exists()]
        return (not missing), missing

    def third_party_ready(self):
        missing = [n for n, rel in THIRD_PARTY_PROBES.items()
                   if not (self.root / "third_party" / n / rel).exists()]
        return (not missing), missing

    def build_tools_ready(self):
        d = self.root / "build" / "tools"
        missing = [n for n in ("eerecomp.exe", "vurecomp.exe") if not (d / n).exists()]
        return (not missing), missing

    def scripts_dir(self):
        return self.root / "scripts"

    def portable_ps1(self):
        return self.scripts_dir() / "portable.ps1"

    # PATCH: added prepare_ps1 for PowerShell port
    def prepare_ps1(self):
        return self.scripts_dir() / "prepare.ps1"

    # ------------------------------------------------------------- state

    def state(self, name):
        """One word the launcher shows, plus what to do next.
        Order matters: engine, toolchain, setup, build, ready."""
        if not self.root.exists():
            return "no-engine", "engine_root is missing. Point engine.json at the engine root."
        ok, missing = self.toolchain_ready()
        if not ok:
            return "no-toolchain", "Toolchain missing: %s. Press Setup toolchain." % ", ".join(missing)
        tp_ok, tp_missing = self.third_party_ready()
        bt_ok, bt_missing = self.build_tools_ready()
        if not tp_ok or not bt_ok:
            parts = []
            if not tp_ok:
                parts.append("third_party: %s" % ", ".join(tp_missing))
            if not bt_ok:
                parts.append("build tools: %s" % ", ".join(bt_missing))
            # PATCH: message updated for PowerShell port
            return "needs-setup", "Run prepare.ps1. Absent: %s" % "; ".join(parts)
        if not self.game_dir_exists(name):
            return "needs-build", "Not built yet. Set your own disc image and press Build."
        if not self.ps2run_exe(name):
            return "needs-build", "build/native-%s has no ps2run.exe. Press Build." % name
        return "ready", ""

    def detect_elf(self, name):
        cnf = self.game_dir(name) / "disc" / "SYSTEM.CNF"
        if not cnf.exists():
            cnf = self.game_dir(name) / "SYSTEM.CNF"
        if not cnf.exists():
            return None
        text = cnf.read_text(encoding="latin-1", errors="ignore")
        m = re.search(r'BOOT2\s*=\s*cdrom0:\\([A-Za-z0-9_.]+);', text)
        if not m:
            m = re.search(r'BOOT\s*=\s*cdrom0:\\([A-Za-z0-9_.]+);', text)
        return m.group(1) if m else None


# --------------------------------------------------------------- profiles

def profile_path(s):
    return PROFILES_DIR / (s + ".json")


def load_profiles():
    out = []
    if PROFILES_DIR.exists():
        for p in sorted(PROFILES_DIR.glob("*.json")):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue
            s = data.get("name") or p.stem
            out.append({"slug": s, "title": data.get("title") or s,
                        "path": p, "data": data})
    return out


def write_profile(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def delete_profile(path):
    Path(path).unlink(missing_ok=True)




def resolve_source_iso(src):
    """Resolve source_iso to absolute path. Supports absolute and relative (to BASE_DIR)."""
    if not src:
        return None
    p = Path(src)
    if not p.is_absolute():
        p = (BASE_DIR / p).resolve()
    return p

def new_profile_data(s, title, source_iso=""):
    """A fresh profile: DEFAULTS merged with the few per-game fields."""
    return {
        "name": s,
        "title": title or s,
        "elf": "",
        "memcard": s + ".ps2",
        "settings": dict(DEFAULTS, source_iso=source_iso),
    }


# ------------------------------------------------------------ toolchain io

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

# PATCH: removed mingit and busybox from _TOOL_SUBDIRS (PowerShell port does not need them)
_TOOL_SUBDIRS = (
    "llvm-mingw/bin", "cmake/bin", "ninja", "python",
)


def toolchain_env(engine_root):
    """PATH with the portable toolchain in front, the way env.ps1 sets it."""
    tp = Path(engine_root) / "tools" / "portable"
    parts = [str(tp / rel.replace("/", os.sep)) for rel in _TOOL_SUBDIRS]
    parts.append(os.environ.get("SystemRoot", r"C:\Windows") + r"\System32")
    parts.append(os.environ.get("PATH", ""))
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join(p for p in parts if p)
    # The build runs python; make their output readable and ordered.
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    return env


def run_streaming(cmd, cwd, on_line=None, env=None):
    proc = subprocess.Popen(cmd, cwd=str(cwd), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, text=True,
                            encoding="utf-8", errors="replace", bufsize=1,
                            creationflags=_NO_WINDOW)
    if proc.stdout is not None:
        for raw in proc.stdout:
            if on_line is not None:
                on_line(raw.rstrip("\r\n"))
        proc.stdout.close()
    return proc.wait()


class Runner:
    def __init__(self, engine, prof):
        self.engine = engine
        d = prof.get("data", {}) or {}
        self.id = prof["slug"]
        self.title = prof.get("title") or self.id
        self.settings = d.get("settings", {}) or {}
        self.elf = d.get("elf") or None
        self.memcard = d.get("memcard") or (self.id + ".ps2")
        self._env = d.get("env", {})
        if not isinstance(self._env, dict):
            self._env = {}
        self.process = None
        self._reader = None
        self._lines = []
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- paths

    def paths(self):
        e = self.engine
        elf = self.elf or e.detect_elf(self.id)
        return {
            "game_dir": e.game_dir(self.id),
            "game_exists": e.game_dir_exists(self.id),
            "disc_iso": e.disc_iso(self.id),
            "elf": e.elf_path(self.id, elf) if elf else None,
            "elf_name": elf,
            "exe": e.ps2run_exe(self.id),
            "memcard": e.memcard_path(self.id, self.memcard),
            "logs": e.logs_dir(self.id),
            "ee_live": e.ee_live_dir(self.id),
            "entries": e.entries_txt(self.id),
            "keys": e.game_dir(self.id) / "keys.ini",
        }

    def state(self):
        return self.engine.state(self.id)

    def can_play(self):
        q = self.paths()
        return bool(q["exe"]) and q["elf"] is not None and Path(q["elf"]).exists()

    def play_block_reason(self):
        q = self.paths()
        if not q["game_exists"]:
            return "This game has not been built yet. Press Build first."
        if not q["exe"]:
            return "build/native-%s has no ps2run.exe. Press Build first." % self.id
        if not q["elf"]:
            return "No boot ELF found. Set the elf field in the profile, or build first."
        if not Path(q["elf"]).exists():
            return "The boot ELF is not on disk yet: %s. Press Build first." % q["elf"]
        if not Path(q["disc_iso"]).exists():
            return "disc.iso is missing: %s. Press Build first." % q["disc_iso"]
        return None

    # -------------------------------------------------------------- command

    def command(self):
        q = self.paths()
        if not q["exe"]:
            raise FileNotFoundError("ps2run.exe is not built yet")
        if not q["elf"]:
            raise FileNotFoundError("the boot ELF is unknown yet")
        s = self.settings
        cmd = [str(q["exe"]), str(q["elf"]),
               "--disc", str(q["disc_iso"]),
               "--game-dir", str(q["game_dir"]),
               "--memcard", str(q["memcard"])]
        if s.get("widescreen"):
            cmd.append("--widescreen")
        patches = s.get("patches")
        if isinstance(patches, str) and patches.strip():
            pp = Path(patches.strip())
            if not pp.is_absolute():
                pp = q["game_dir"] / pp
            cmd += ["--patches", str(pp)]
        cmd.append("--fullscreen" if s.get("fullscreen") else "--window")
        return cmd

    def environment(self):
        env = os.environ.copy()
        s = self.settings

        def put(key, value):
            if value is None or value == "":
                env.pop(key, None)
            else:
                env[key] = str(value)

        put("PS2_WINDOW_TITLE", self.title or self.id)

        try:
            scale = int(s.get("scale", 1))
        except (TypeError, ValueError):
            scale = 1
        put("PS2_SCALE", scale if scale > 1 else None)

        backend = s.get("backend", "auto")
        put("PS2_GPU_BACKEND", backend if backend in ("dx12", "vulkan") else None)

        shader = s.get("shader", "dxc")
        put("PS2_DX12_COMPILER", shader if backend == "dx12" and shader in ("fxc", "dxc") else None)

        put("PS2_ONE_THREAD", "1" if s.get("one_thread") else None)
        put("PS2_NO_SPIN_SKIP", "1" if not s.get("spin_skip", True) else None)
        put("PS2_VIF_DEFER", None if s.get("vif_defer", True) else "0")
        put("PS2_AUDIO_STRETCH", None if s.get("audio_stretch", True) else "0")

        lang = s.get("language", "auto")
        put("PS2_LANGUAGE", lang if lang != "auto" else None)

        put("PS2_EE_LIVE_BG", "0" if not s.get("live_bg", False) else None)

        opt = s.get("live_opt", "-O1")
        put("PS2_EE_LIVE_OPT", opt if opt in ("-O0", "-O1", "-O2", "-O3") and opt != "-O1" else None)

        quick = s.get("live_quick", "-O0")
        put("PS2_EE_LIVE_QUICK", quick if quick in ("off", "-O0", "-O1") and quick != "-O0" else None)

        try:
            jobs = int(s.get("live_jobs", 0))
        except (TypeError, ValueError):
            jobs = 0
        put("PS2_EE_LIVE_JOBS", jobs if jobs > 0 else None)

        put("PS2_VU_INTERPRET", "1" if s.get("vu_interpret") else None)
        put("PS2_VU0_INTERPRET", "1" if s.get("vu0_interpret") else None)

        for key, value in self._env.items():
            env[str(key)] = str(value)
        return env

    def env_shown(self):
        """The PS2_* variables this profile sets, for the Inspect window."""
        base = os.environ
        cur = self.environment()
        return {k: v for k, v in cur.items()
                if k.startswith("PS2_") and base.get(k) != v}

    # ---------------------------------------------------------------- build

    # PATCH: build_command now uses powershell + port.ps1 instead of bash + port.sh
    def build_command(self):
        e = self.engine
        src_raw = self.settings.get("source_iso")
        if not src_raw:
            raise ValueError("Set your own disc image in the header first.")
        src = resolve_source_iso(src_raw)
        if not src or not src.exists():
            raise FileNotFoundError("Source disc image not found: %s" % src)
        
        # PATCH: use port.ps1 instead of port.sh
        script = e.scripts_dir() / "port.ps1"
        if not script.exists():
            raise FileNotFoundError("port.ps1 not found: %s" % script)
        
        ok, missing = e.toolchain_ready()
        if not ok:
            raise FileNotFoundError("Toolchain incomplete: %s. Run Setup toolchain." % ", ".join(missing))
        tp_ok, _ = e.third_party_ready()
        bt_ok, _ = e.build_tools_ready()
        if not tp_ok or not bt_ok:
            raise FileNotFoundError("Engine setup incomplete. Run Setup toolchain (it runs prepare.ps1).")

        # PATCH: call powershell.exe with port.ps1
        cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
               "-File", str(script),
               "-Name", self.id,
               "-Source", str(src),
               "-Root", str(e.root),
               "-Python", str(BASE_DIR / "runtime" / "python" / "python.exe")]

        s = self.settings
        if not s.get("build_explore", True):
            cmd.append("-NoExplore")
        try:
            frames = int(s.get("build_frames", 0))
        except (TypeError, ValueError):
            frames = 0
        if frames > 0:
            cmd += ["-Frames", str(frames)]
        try:
            rounds = int(s.get("build_rounds", 0))
        except (TypeError, ValueError):
            rounds = 0
        if rounds > 0:
            cmd += ["-Rounds", str(rounds)]
        return cmd

    def build_env(self):
        return toolchain_env(self.engine.root)

    # ---------------------------------------------------------------- setup

    # PATCH: setup_steps now uses powershell + prepare.ps1 instead of bash + setup.sh
    def setup_steps(self):
        """Two ordered steps, each (label, argv, cwd, env).
        1 unpacks the portable toolchain (portable.ps1). 2 fetches third_party
        and builds eerecomp/vurecomp (prepare.ps1) inside that PATH.
        bootstrap.ps1 is never called: it installs winget packages, demands a
        git repo in the engine root, and writes a stranger's git identity."""
        e = self.engine
        steps = []

        ps1 = e.portable_ps1()
        if ps1.exists():
            tp = e.toolchain_dir()
            steps.append(("Portable toolchain",
                          ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                           "-File", str(ps1), "-Dir", str(tp), "-ForApp"],
                          e.root, os.environ.copy()))
        else:
            steps.append(("Portable toolchain", None, e.root, os.environ.copy()))

        # PATCH: use prepare.ps1 instead of setup.sh
        prep = e.prepare_ps1()
        if prep.exists():
            steps.append(("Engine setup (third_party + build tools)",
                          ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                           "-File", str(prep), "-Root", str(e.root)],
                          e.root, toolchain_env(e.root)))
        else:
            steps.append(("Engine setup", None, e.root, toolchain_env(e.root)))

        return steps

    # ------------------------------------------------------------------ run

    def running(self):
        return self.process is not None and self.process.poll() is None

    def start(self, on_line=None):
        if self.running():
            raise RuntimeError("already running")
        reason = self.play_block_reason()
        if reason:
            raise FileNotFoundError(reason)

        with self._lock:
            self._lines = []

        self.process = subprocess.Popen(
            self.command(), cwd=str(self.engine.root), env=self.environment(),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            creationflags=_NO_WINDOW)

        def pump():
            stream = self.process.stdout
            if stream is None:
                return
            for raw in stream:
                line = raw.rstrip("\r\n")
                with self._lock:
                    self._lines.append(line)
                    if len(self._lines) > 20000:
                        del self._lines[:5000]
                if on_line is not None:
                    on_line(line)
            stream.close()

        self._reader = threading.Thread(target=pump, daemon=True)
        self._reader.start()

    def wait(self):
        if self.process is None:
            return None
        code = self.process.wait()
        if self._reader is not None:
            self._reader.join(timeout=3.0)
        return code

    def stop(self):
        """Hard stop: the card is written at exit, TerminateProcess skips that."""
        if not self.running():
            return
        self.process.terminate()
        try:
            self.process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            self.process.kill()

    def tail(self, count=200):
        with self._lock:
            return list(self._lines[-count:])

    # -------------------------------------------------------------- summary

    def latest_log(self):
        d = self.paths()["logs"]
        if not d.exists():
            return None
        logs = sorted(d.glob("ps2run_*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        return logs[0] if logs else None

    def summary(self, log_path=None):
        path = Path(log_path) if log_path else self.latest_log()
        if path is None or not path.exists():
            return {"status": "No Log", "log": None}

        text = path.read_text(encoding="utf-8", errors="replace")

        stops = len(re.findall(r"translating it now, the game waits", text))
        batches = re.findall(r"switched in (\d+) functions of the program", text)
        pauses = [float(x) for x in re.findall(r"switched in after ([\d.]+) s", text)]
        placed = len(re.findall(r"a module of it was placed", text))

        frames = 0
        m = re.search(r"\[ee\] stopped after (\d+) frames", text)
        if m:
            frames = int(m.group(1))

        silence = None
        m = re.search(r"about ([\d.]+) s of silence", text)
        if m:
            silence = float(m.group(1))

        sound = wall = None
        m = re.search(r"the device got ([\d.]+) s of sound in ([\d.]+) s", text)
        if m:
            sound, wall = float(m.group(1)), float(m.group(2))

        pace = None
        m = re.search(r"one every ([\d.]+)", text)
        if m:
            pace = float(m.group(1))

        failed = bool(re.search(r"cannot load|\[crash\]|the game stops|missing code at 0x", text))
        clean_exit = bool(re.search(r"\[ee\] stopped after", text))
        max_pause = max(pauses) if pauses else 0.0

        if failed:
            status = "Failed"
        elif stops > 0 or batches or max_pause >= 5.0:
            status = "Warning"
        elif not clean_exit:
            status = "Unknown"
        else:
            status = "OK"

        return {
            "status": status, "log": str(path), "frames": frames,
            "stops": stops, "batches": len(batches),
            "batch_functions": sum(int(x) for x in batches),
            "pauses": len(pauses), "max_pause": round(max_pause, 2),
            "placed": placed, "silence": silence, "sound": sound,
            "wall": wall, "pace": pace, "clean_exit": clean_exit,
        }