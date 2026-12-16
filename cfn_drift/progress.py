"""Live audit progress on stderr, without changing report or stdout formats."""
import os
import threading
import time

from .display import clean
from .reporting import stack_name


def elapsed(seconds):
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


class AuditProgress:
    def __init__(self, stream, enabled=None):
        self.stream = stream
        self.tty = stream.isatty()
        self.enabled = self.tty if enabled is None else enabled
        self.known = set()
        self.completed = set()
        self.errors = 0
        self.stack = None
        self.phase = "Discovering stacks"
        self.start = time.monotonic()
        self.phase_start = self.start
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = None

    def __enter__(self):
        if self.enabled:
            self._draw()
            self.thread = threading.Thread(target=self._heartbeat, daemon=True)
            self.thread.start()
        return self

    def _heartbeat(self):
        while not self.stop.wait(1 if self.tty else 15):
            self._draw()

    def _line(self, final=False):
        n, total = len(self.completed), len(self.known)
        now = time.monotonic()
        if total:
            fill = 18 * n // total
            bar = "#" * fill + "-" * (18 - fill)
            prefix = f"[{bar}] {n}/{total} ({100 * n // total:3d}%)"
        else:
            prefix = "[------------------] 0/?"
        if final:
            return f"Audit {self.phase.lower()}: {n}/{total} stacks | {self.errors} errors | {elapsed(now-self.start)}"
        name = f" | {clean(stack_name(self.stack))}" if self.stack else ""
        return (f"{prefix} | {elapsed(now-self.start)} | {self.phase}"
                f" {elapsed(now-self.phase_start)}{name}")

    def _draw(self, final=False):
        if not self.enabled:
            return
        with self.lock:
            line = self._line(final)
            try:
                if self.tty:
                    try:
                        columns = os.get_terminal_size(self.stream.fileno()).columns
                        width = max(1, columns - 1) if columns else 119
                    except (OSError, ValueError):
                        width = 119
                    if len(line) > width:
                        line = line[:max(0, width-1)] + "…"
                    self.stream.write("\r\x1b[2K" + line + ("\n" if final else ""))
                else:
                    self.stream.write(line + "\n")
                self.stream.flush()
            except (OSError, ValueError):
                # A disconnected progress stream must not abort the audit.
                self.enabled = False

    def discover(self, stacks):
        with self.lock:
            self.known.update(stacks)
        self._draw()

    def stage(self, phase, stack=None):
        with self.lock:
            if stack is not None:
                self.known.add(stack)
            if phase != self.phase or stack != self.stack:
                self.phase_start = time.monotonic()
            self.stack, self.phase = stack, phase
        self._draw()

    def complete(self, stack, error=False):
        with self.lock:
            self.known.add(stack)
            if stack not in self.completed:
                self.completed.add(stack)
                self.errors += bool(error)
            self.stack = stack
            self.phase = "Stack error" if error else "Stack processed"
            self.phase_start = time.monotonic()
        self._draw()

    def __exit__(self, exc_type, exc, traceback):
        self.stop.set()
        if self.thread is not None:
            self.thread.join()
        with self.lock:
            self.phase = ("Interrupted" if exc_type is KeyboardInterrupt else
                          "Failed" if exc_type else "Finished")
            self.stack = None
        self._draw(final=True)
