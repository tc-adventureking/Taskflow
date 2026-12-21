"""Resolve installed tools separately from a source checkout. No PATH edits."""

from pathlib import Path
import json
import os
import shutil

APP = Path(__file__).resolve().parents[1]
INFO = APP / "installation.json"
BETA = "0.21.0-beta.1"
CONFIG = json.loads(INFO.read_bytes()) if INFO.is_file() else {}
MANIFEST = APP / "codex/plugins/taskflow/.codex-plugin/plugin.json"
VERSION = CONFIG.get("version") or (
    json.loads(MANIFEST.read_bytes())["version"] if MANIFEST.is_file() else BETA
)


def cli():
    if CONFIG:
        return APP / "cli/bin/codex.exe"
    return (
        APP.parent
        / "work/p2/codex-cli/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe"
    )


def node():
    installed = CONFIG.get("node")
    if installed and Path(installed).is_absolute() and Path(installed).is_file():
        return installed
    return shutil.which("node.exe")


def edge():
    for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        value = os.getenv(key)
        if value:
            exe = Path(value) / "Microsoft/Edge/Application/msedge.exe"
            if exe.is_absolute() and exe.is_file():
                return str(exe)
    return shutil.which("msedge.exe")
