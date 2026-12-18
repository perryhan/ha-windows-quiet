#!/usr/bin/env python3
"""Build the Windows bridge release asset from the same files as the repo."""
from __future__ import annotations

from pathlib import Path, PurePosixPath
import hashlib
import json
import os
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = ROOT / "windows"
BRIDGE = ROOT / "bridge"
FIXED_TIME = (2026, 1, 1, 0, 0, 0)


def version() -> str:
    return json.loads((ROOT / "custom_components" / "windows_quiet" / "manifest.json").read_text(encoding="utf-8"))["version"]


def runtime_files() -> list[str]:
    text = (WINDOWS / "Install-WindowsQuiet.ps1").read_text(encoding="ascii")
    match = re.search(r"\$runtimeFiles\s*=\s*@\((.*?)\)", text, re.S)
    if not match:
        raise SystemExit("Could not read runtimeFiles from the Windows installer")
    names = re.findall(r"'([^']+)'", match.group(1))
    if len(names) != len(set(names)):
        raise SystemExit("Duplicate runtime file in installer")
    for name in names:
        if PurePosixPath(name).name != name or not (BRIDGE / name).is_file():
            raise SystemExit(f"Invalid or missing bridge runtime file: {name}")
    return names


def build(out_dir: Path | None = None) -> tuple[Path, Path]:
    v = version()
    out_dir = out_dir or ROOT / "dist"
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / f"windows-quiet-bridge-v{v}.zip"
    entries = [("Install-WindowsQuiet.cmd", WINDOWS / "Install-WindowsQuiet.cmd"),
               ("Install-WindowsQuiet.ps1", WINDOWS / "Install-WindowsQuiet.ps1"),
               ("README.txt", WINDOWS / "README.txt")]
    entries += [(f"bridge/{name}", BRIDGE / name) for name in runtime_files()]
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, path in entries:
            info = zipfile.ZipInfo(arcname, date_time=FIXED_TIME)
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, path.read_bytes())
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    sums = out_dir / f"windows-quiet-bridge-v{v}.zip.sha256"
    sums.write_text(f"{digest}  {archive.name}\n", encoding="ascii")
    return archive, sums


if __name__ == "__main__":
    archive, checksum = build()
    print(archive)
    print(checksum.read_text(encoding="ascii").strip())
