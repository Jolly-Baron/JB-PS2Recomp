# JB PS2Recomp

Static recompilation launcher for PS2 discs, by Jolly Baron.

Add a disc image. Build. Play.

## Release archive

Unpack and run JB-PS2Recomp.bat. The archive is self-contained.

## Source clone

Requires a local Python runtime with Tk. Setup toolchain fetches missing build tools.

## Layout

- launcher.py, engine.py, theme.py, dialogs.py, ui_*.py : launcher window.
- JB-PS2Recomp.bat : entry point.
- engine/scripts/ : build pipeline.
- profiles/ : one file per added game. Empty in the repo.
- discs/ : disc images for recompilation. Put your ISO/CHD here.
- assets/ : icon and UI assets.

## License

Scripts are MIT, (c) Jolly Baron. Bundled components retain their licenses.
