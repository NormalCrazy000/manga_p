"""Disegna gli scheletri di assets/poses/: da ogni <nome>.json (formato OpenPose) il suo <nome>.png.

Da lanciare dopo aver aggiunto o modificato un JSON: uv run scripts/render_poses.py
"""

from pathlib import Path

from manga.poses import render_png

POSES = Path(__file__).resolve().parent.parent / "assets/poses"

if __name__ == "__main__":
    for path in sorted(POSES.glob("*.json")):
        print(render_png(path))
