"""OpenRGB headless-server lifecycle — Qt-free subprocess management.

The backend architecture: Pulse spawns a HEADLESS OpenRGB (the bundled
`OpenRGB.exe --server`; run with --server and without --gui the process is
a pure daemon on a TCP port) OR connects to one the owner already runs.
We only ever terminate a process we spawned ourselves.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time

from pulse_hwm.rgb.drivers.openrgb import protocol as P


class OrgbServerNotFound(FileNotFoundError):
    """No bundled/configured server binary exists on this machine."""


class OrgbServerNotStarted(RuntimeError):
    """The spawned server never came up (early exit / start timeout)."""


def _port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _find_bundled() -> str:
    """Locate the bundled OpenRGB.exe: the PyInstaller onedir app dir
    (frozen build) or the dev repo's pulse_hwm/assets dir."""
    roots: list[str] = []
    if hasattr(sys, "frozen"):
        roots.append(os.path.dirname(sys.executable))
        if hasattr(sys, "_MEIPASS"):
            roots.append(sys._MEIPASS)  # noqa: SLF001 — PyInstaller data root
    # this file is pulse_hwm/rgb/drivers/openrgb/server.py: four levels
    # up from its folder is the repo root
    repo = os.path.dirname(os.path.abspath(__file__))
    for _ in range(4):
        repo = os.path.dirname(repo)
    roots.append(repo)

    for root in roots:
        for probe in (
            os.path.join(root, "openrgb", "OpenRGB.exe"),
            os.path.join(root, "pulse_hwm", "assets", "openrgb", "OpenRGB.exe"),
        ):
            if os.path.isfile(probe):
                return probe
    raise OrgbServerNotFound("OpenRGB.exe not found under app assets")


def _kill_with_parent(proc: subprocess.Popen):
    """Tie the spawned server's life to ours (Windows job object).

    stop() covers a clean quit, but a crash, Task Manager "End task" or a
    debugger kill skipped it and left OpenRGB running in the background.
    With KILL_ON_JOB_CLOSE, Windows ends the child as soon as the last
    handle to the job closes — which happens when this process exits for
    any reason. Optional: returns None (old behavior) if it can't be set up.
    """
    if sys.platform != "win32":
        return None
    try:
        import win32api
        import win32con
        import win32job

        job = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(
            job, win32job.JobObjectExtendedLimitInformation
        )
        info["BasicLimitInformation"][
            "LimitFlags"
        ] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(
            job, win32job.JobObjectExtendedLimitInformation, info
        )
        handle = win32api.OpenProcess(
            win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE,
            False,
            proc.pid,
        )
        try:
            win32job.AssignProcessToJobObject(job, handle)
        finally:
            win32api.CloseHandle(handle)
        return job
    except Exception:
        return None


class OrgbServer:
    """Spawn/attach policy for one SDK server endpoint."""

    def __init__(self, port: int = P.DEFAULT_PORT) -> None:
        self._port = port
        self._proc: subprocess.Popen[bytes] | None = None  # OUR child only
        self._job = None  # Windows job handle; must live as long as the child

    @property
    def port(self) -> int:
        return self._port

    def is_port_open(self) -> bool:
        """True when SOMETHING serves the SDK on our port right now (either
        a leftover of ours or a server the owner started)."""
        return _port_open(self._port)

    def ensure_running(self) -> str:
        """Make sure a server answers on the port; return the binary path
        used ("" when an already-running server was found)."""
        if self.is_port_open():
            return ""
        exe = _find_bundled()
        kwargs: dict = (
            {"creationflags": subprocess.CREATE_NO_WINDOW}
            if sys.platform == "win32"
            else {}
        )
        proc = subprocess.Popen(
            [exe, "--server", "--server-port", str(self._port)],
            **kwargs,
        )
        self._job = _kill_with_parent(proc)
        deadline = time.monotonic() + 60.0  # first run does full HW detection
        while time.monotonic() < deadline:
            if self.is_port_open():
                self._proc = proc
                return exe
            if proc.poll() is not None:
                raise OrgbServerNotStarted(
                    f"OpenRGB exited early with rc={proc.returncode}"
                )
            time.sleep(0.25)
        proc.terminate()
        raise OrgbServerNotStarted("OpenRGB --server never took the port (60s)")

    def stop(self) -> None:
        """Best-effort terminate of OUR child; foreign servers are left."""
        proc = self._proc
        self._proc = None
        self._job = None  # dropping the handle also ends the job's process
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        except OSError:
            pass
