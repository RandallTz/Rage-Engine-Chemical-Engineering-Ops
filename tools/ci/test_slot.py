"""Run one heavy command when a machine-wide slot is free.

    python tools/ci/test_slot.py -- python -m pytest -q tests/test_x.py

All sessions and worktrees of one user share the same slots (ENGINE_TEST_SLOTS, default 4),
so parallel sessions do not start more test processes than the computer can run.
The operating system releases a slot when its owner ends, also after a crash.
The command runs below normal priority and its exit code is returned unchanged.
A command started inside a slot does not take a second one.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

DIRECTORY = Path(os.environ.get("ENGINE_TEST_SLOT_DIR") or Path.home() / ".engine-test-slots")
INSIDE = "ENGINE_TEST_SLOT_HELD"


def _try_lock(path):
    handle = open(path, "a+b")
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


def acquire(slots, poll=2.0):
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    told = False
    while True:
        for index in range(slots):
            handle = _try_lock(DIRECTORY / f"slot-{index}.lock")
            if handle:
                return index, handle, time.monotonic() - started
        if not told:
            print(f"[test-slot] all {slots} slots are busy; waiting", file=sys.stderr, flush=True)
            told = True
        time.sleep(poll)


def _run(command, env):
    options = {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS} if os.name == "nt" else {}
    process = subprocess.Popen(command, env=env, **options)
    print(f"[test-slot] running PID {process.pid}", file=sys.stderr, flush=True)
    try:
        return process.wait()
    except KeyboardInterrupt:
        process.terminate()
        process.wait()
        return 130


def main(arguments):
    command = arguments[1:] if arguments[:1] == ["--"] else arguments
    if not command:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        slots = int(os.environ.get("ENGINE_TEST_SLOTS", "4"))
    except ValueError:
        slots = 0
    if slots < 1:
        print("ENGINE_TEST_SLOTS must be a positive integer", file=sys.stderr)
        return 2
    if os.environ.get(INSIDE):
        return _run(command, dict(os.environ))
    index, handle, waited = acquire(slots)
    print(f"[test-slot] slot {index + 1} of {slots} after {waited:.0f} s", file=sys.stderr, flush=True)
    try:
        return _run(command, {**os.environ, INSIDE: str(index)})
    finally:
        handle.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
