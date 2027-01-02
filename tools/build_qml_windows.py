"""Standalone Windows x64 build helper for the PySide6 + QML application."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def build_nuitka(*, onefile: bool = False, output_dir: Path | None = None, allow_toolchain_download: bool = False) -> int:
    out = output_dir or (ROOT / "dist_qml")
    out.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-m", "nuitka",
        "--standalone",
        "--windows-console-mode=attach",
        "--enable-plugin=pyside6",
        "--include-module=CivitAI_Image_grabber_upstream.civit_image_downloader",
        "--include-module=zip_downloads",
        "--include-module=tools.audit_collection",
        "--include-qt-plugins=qml,platforms,styles,iconengines,imageformats",
        f"--include-data-dir={ROOT / 'ui_qml' / 'qml'}=ui_qml/qml",
        f"--include-data-files={ROOT / 'core' / 'civitai_image_tags.json'}=core/civitai_image_tags.json",
        f"--include-data-dir={ROOT / 'CivitAI_Image_grabber_upstream'}=CivitAI_Image_grabber_upstream",
        f"--include-data-files={ROOT / 'zip_downloads.py'}=zip_downloads.py",
        f"--include-data-files={ROOT / 'core' / 'civitai_image_tags.json'}=core/civitai_image_tags.json",
        f"--output-dir={out}",
        str(ROOT / "app_qml.py"),
    ]
    if allow_toolchain_download:
        cmd[3:3] = ["--assume-yes-for-downloads", "--mingw64"]
    if onefile:
        cmd.insert(3, "--onefile")
    icon = ROOT / "icon.ico"
    if icon.is_file():
        cmd.append(f"--windows-icon-from-icon={icon}")
    print("Running:", " ".join(cmd))
    return subprocess.call(cmd, cwd=ROOT)


def build_pyside6_deploy() -> int:
    exe = Path(sys.executable).with_name("pyside6-deploy.exe")
    if not exe.is_file():
        exe_str = shutil.which("pyside6-deploy")
        if not exe_str:
            print("pyside6-deploy not found in PATH.", file=sys.stderr)
            return 1
        exe = Path(exe_str)
    cmd = [str(exe), str(ROOT / "app_qml.py"), "-f"]
    print("Running:", " ".join(cmd))
    return subprocess.call(cmd, cwd=ROOT)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Windows x64 distribution for ParserPNGCitivAiRed QML UI")
    parser.add_argument("--backend", choices=("nuitka", "pyside6-deploy"), default="nuitka")
    parser.add_argument("--onefile", action="store_true", help="Build single-file executable (only after standalone is verified)")
    parser.add_argument("--allow-toolchain-download", action="store_true",
                        help="Allow Nuitka to download its Windows build tools into the user cache")
    args = parser.parse_args()
    if args.backend == "pyside6-deploy":
        return build_pyside6_deploy()
    return build_nuitka(onefile=args.onefile, allow_toolchain_download=args.allow_toolchain_download)


if __name__ == "__main__":
    raise SystemExit(main())
