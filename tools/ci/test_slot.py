"""Run one heavy command when a machine-wide slot is free.

    python tools/ci/test_slot.py -- python -m pytest -q tests/test_x.py
    python tools/ci/test_slot.py --light -- node tools/roadmap_board/build_board.mjs --check

All sessions and worktrees of one user share the same slots: ENGINE_TEST_SLOTS (default 4) for
heavy commands and ENGINE_TEST_LIGHT_SLOTS (default 2) for commands of about a minute (--light).
Waiting commands start in order of arrival. The command runs below normal priority and its exit
code is returned unchanged. A command started inside a slot does not take a second one.
The operating system releases a slot when its owner ends, also after a crash. On Windows the
command and its children end with their owner, and together they may commit at most
ENGINE_TEST_MEMORY_GB (default 8), so a runaway probe fails alone. A --light command is ended
after ENGINE_TEST_LIGHT_MINUTES (default 10) with exit code 124: run it again without --light.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

DIRECTORY = Path(os.environ.get("ENGINE_TEST_SLOT_DIR") or Path.home() / ".engine-test-slots")
INSIDE = "ENGINE_TEST_SLOT_HELD"


def _try_lock(path, mode="a+b"):
    try:
        handle = open(path, mode)
    except OSError:
        return None
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle
    except OSError:
        handle.close()
        return None


def _remove(path):
    try:
        path.unlink()
    except OSError:
        pass


def _is_first(ticket):
    """True when no living command of the same lane arrived earlier."""
    for other in sorted(ticket.parent.glob("*.ticket")):
        if other.name >= ticket.name:
            return True
        handle = _try_lock(other, "r+b")
        if handle is None and other.exists():
            return False
        if handle:
            handle.close()
            _remove(other)
    return True


def acquire(lane, slots, poll=0.5):
    queue = DIRECTORY / f"queue-{lane}"
    queue.mkdir(parents=True, exist_ok=True)
    ticket = queue / f"{time.time_ns():020d}-{os.getpid()}.ticket"
    held = _try_lock(ticket)
    prefix = "slot" if lane == "heavy" else "light"
    started = time.monotonic()
    told = False
    try:
        while True:
            if _is_first(ticket):
                for index in range(slots):
                    handle = _try_lock(DIRECTORY / f"{prefix}-{index}.lock")
                    if handle:
                        return index, handle, time.monotonic() - started
            if not told:
                print(f"[test-slot] waiting for one of {slots} {lane} slots", file=sys.stderr, flush=True)
                told = True
            time.sleep(poll)
    finally:
        if held:
            held.close()
        _remove(ticket)


def _confine(process, gigabytes):
    """Windows job: ends the process tree with this process and caps its committed memory."""
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                    ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", wintypes.DWORD),
                    ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("ProcessMemory", ctypes.c_size_t),
                    ("JobMemory", ctypes.c_size_t), ("i", ctypes.c_size_t), ("j", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    limits = Extended()
    limits.Basic.LimitFlags = 0x2000 | 0x200  # KILL_ON_JOB_CLOSE | JOB_MEMORY
    limits.JobMemory = int(gigabytes * 1024 ** 3)
    job = kernel.CreateJobObjectW(None, None)
    if not (job and kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and kernel.AssignProcessToJobObject(job, int(process._handle))):
        if process.poll() is None:
            print("[test-slot] warning: no memory limit could be applied", file=sys.stderr, flush=True)
    return job  # never closed here: the system closes it when this process ends


def _end_tree(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
    else:
        process.terminate()
    process.wait()


def _run(command, env, gigabytes=None, minutes=None):
    options = {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS} if os.name == "nt" else {}
    process = subprocess.Popen(command, env=env, **options)
    if os.name == "nt" and gigabytes:
        _confine(process, gigabytes)
    print(f"[test-slot] running PID {process.pid}", file=sys.stderr, flush=True)
    try:
        return process.wait(timeout=minutes and minutes * 60)
    except subprocess.TimeoutExpired:
        _end_tree(process)
        print(f"[test-slot] ended after {minutes:g} min in the light lane: run it without --light",
              file=sys.stderr, flush=True)
        return 124
    except KeyboardInterrupt:
        process.terminate()
        process.wait()
        return 130


def main(arguments):
    lane = "light" if arguments[:1] == ["--light"] else "heavy"
    arguments = arguments[1:] if lane == "light" else arguments
    command = arguments[1:] if arguments[:1] == ["--"] else arguments
    if not command:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        slots = int(os.environ.get("ENGINE_TEST_SLOTS" if lane == "heavy" else "ENGINE_TEST_LIGHT_SLOTS",
                                   "4" if lane == "heavy" else "2"))
        gigabytes = float(os.environ.get("ENGINE_TEST_MEMORY_GB", "8"))
        minutes = float(os.environ.get("ENGINE_TEST_LIGHT_MINUTES", "10"))
    except ValueError:
        slots = gigabytes = minutes = 0
    if slots < 1 or not gigabytes > 0 or not minutes > 0:
        print("The slot counts, ENGINE_TEST_MEMORY_GB and ENGINE_TEST_LIGHT_MINUTES must be positive numbers", file=sys.stderr)
        return 2
    if os.environ.get(INSIDE):
        return _run(command, dict(os.environ))
    index, handle, waited = acquire(lane, slots)
    print(f"[test-slot] {lane} slot {index + 1} of {slots} after {waited:.0f} s", file=sys.stderr, flush=True)
    try:
        return _run(command, {**os.environ, INSIDE: f"{lane}-{index}"}, gigabytes,
                    minutes if lane == "light" else None)
    finally:
        handle.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
