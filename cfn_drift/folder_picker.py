"""Native directory chooser for the machine hosting the localhost console."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from .review import ReviewError
from .local_source import root_path

TK_DIALOG = """
import sys
import tkinter as tk
from tkinter import filedialog
root = tk.Tk()
root.withdraw()
try:
    path = filedialog.askdirectory(parent=root, initialdir=sys.argv[1], title=sys.argv[2], mustexist=True)
finally:
    root.destroy()
if not path:
    sys.exit(1)
print(path)
"""


def command(initial, lang="en"):
    """Choose a local desktop dialog. Paths are arguments, never shell code."""
    title = "Seleccionar carpeta de templates" if lang == "es" else "Select template directory"
    if sys.platform.startswith("linux"):
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            raise ReviewError("No graphical desktop available; enter the directory path manually.")
        zenity = shutil.which("zenity")
        kdialog = shutil.which("kdialog")
        if zenity:
            return [zenity, "--file-selection", "--directory", "--title=" + title,
                    "--filename=" + str(initial) + os.sep]
        if kdialog:
            return [kdialog, "--getexistingdirectory", str(initial), "--title", title]
    if sys.platform == "darwin" and shutil.which("osascript"):
        return ["osascript", "-e", "on run argv", "-e",
                "return POSIX path of (choose folder with prompt (item 2 of argv) default location (POSIX file (item 1 of argv)))",
                "-e", "end run", str(initial), title]
    if importlib.util.find_spec("tkinter") is not None:
        return [sys.executable, "-c", TK_DIALOG, str(initial), title]
    raise ReviewError("No native folder selector available. Install zenity, kdialog or Python Tk, or enter the path manually.")


class FolderPicker:
    def __init__(self, initial="", lang="en"):
        path = Path(initial).expanduser() if initial else Path.home()
        if not path.is_dir():
            path = Path.home()
        self.process = subprocess.Popen(command(path.resolve(), lang),
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        text=True, encoding="utf-8", errors="replace")
        self.started = time.monotonic()

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.communicate()

    def poll(self):
        if self.process.poll() is None:
            if time.monotonic() - self.started > 300:
                self.close()
                raise ReviewError("Folder selection timed out; try again or enter the path manually.")
            return {"running": True}
        output, error = self.process.communicate()
        if self.process.returncode == 1 and (not error.strip() or "-128" in error):
            return {"running": False, "cancelled": True}
        if self.process.returncode != 0:
            raise ReviewError("Native folder selector failed; enter the path manually or check your desktop session.")
        selected = output.rstrip("\r\n")
        if not selected:
            return {"running": False, "cancelled": True}
        return {"running": False, "path": str(root_path(selected))}
