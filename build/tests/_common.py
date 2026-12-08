"""Paths shared by the tests. Run from the repo root:  python -m unittest discover -s build/tests"""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS = Path(__file__).resolve().parent
BUILD = TESTS.parent
REPO = BUILD.parent
ASSETS = REPO / "assets"
SHADERS = REPO / "shaders"

if str(BUILD) not in sys.path:
    sys.path.insert(0, str(BUILD))


def font_path() -> Path | None:
    """Font for the baked labels: $CLAWDTRON_FONT, else assets/font.ttf (not committed)."""
    p = Path(os.environ.get("CLAWDTRON_FONT", ASSETS / "font.ttf"))
    return p if p.is_file() else None


def find_fxc() -> Path | None:
    """fxc.exe from $FXC, PATH, or the newest Windows 10/11 SDK (native or under /mnt/c in WSL)."""
    if os.environ.get("FXC"):
        p = Path(os.environ["FXC"])
        return p if p.is_file() else None
    hit = shutil.which("fxc") or shutil.which("fxc.exe")
    if hit:
        return Path(hit)
    for root in ("C:/Program Files (x86)/Windows Kits/10/bin", "/mnt/c/Program Files (x86)/Windows Kits/10/bin"):
        found = sorted(glob.glob(f"{root}/10.*/x64/fxc.exe"))
        if found:
            return Path(found[-1])
    return None


def _stage(fxc: Path, hlsl: Path) -> Path:
    """Where fxc should read the shader from. Under WSL, fxc.exe cannot always read files on the
    Linux side, so the shader is copied to the Windows temp folder first."""
    if not str(fxc).startswith("/mnt/"):
        return hlsl
    win_tmp = subprocess.run(["cmd.exe", "/c", "echo %TEMP%"], capture_output=True, text=True,
                             cwd="/mnt/c").stdout.strip()
    stage = Path(subprocess.run(["wslpath", win_tmp], capture_output=True, text=True).stdout.strip()) / "clawdtron-test"
    stage.mkdir(parents=True, exist_ok=True)
    src = stage / hlsl.name
    src.write_bytes(hlsl.read_bytes())
    return src


def compile_ps4(fxc: Path, hlsl: Path) -> subprocess.CompletedProcess:
    """Compile like Windows Terminal does (ps_4_0, entry main)."""
    src = _stage(fxc, hlsl)
    return subprocess.run([str(fxc), "/nologo", "/T", "ps_4_0", "/E", "main", src.name, "/Fo", "NUL"],
                          cwd=str(src.parent), stdin=subprocess.DEVNULL, capture_output=True, text=True)


def instruction_slots(fxc: Path, hlsl: Path) -> int:
    """Compile with a listing (/Fc) and return N from '// Approximately N instruction slots used'.

    The listing goes next to the staged copy under WSL (fxc.exe needs a Windows-visible path),
    otherwise into a throwaway temp folder so nothing is written beside the shader."""
    src = _stage(fxc, hlsl)
    with tempfile.TemporaryDirectory() as tmp:
        listing = (src.parent if src != hlsl else Path(tmp)) / (src.stem + ".lst")
        listing.unlink(missing_ok=True)
        fc = listing.name if listing.parent == src.parent else str(listing)
        r = subprocess.run([str(fxc), "/nologo", "/T", "ps_4_0", "/E", "main", src.name, "/Fo", "NUL", "/Fc", fc],
                           cwd=str(src.parent), stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if r.returncode != 0 or not listing.is_file():
            raise RuntimeError(f"fxc failed ({r.returncode}): {r.stdout}{r.stderr}")
        text = listing.read_text(errors="replace")
        if src != hlsl:
            listing.unlink(missing_ok=True)
    m = re.search(r"Approximately\s+(\d+)\s+instruction slots used", text)
    if not m:
        raise RuntimeError("no instruction-slot line in the fxc listing")
    return int(m.group(1))
