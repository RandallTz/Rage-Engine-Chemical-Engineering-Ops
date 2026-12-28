"""The shared test slot limits simultaneous commands and keeps their exit codes."""
import os
import subprocess
import sys
import time
from pathlib import Path

TOOL = str(Path(__file__).resolve().parents[1] / "tools" / "ci" / "test_slot.py")
STAMP = ("import sys,time;f=open(sys.argv[1],'w');f.write(repr(time.time())+' ');f.flush();"
         "time.sleep(1.5);f.write(repr(time.time()));f.close()")


def environment(tmp_path, slots):
    env = {k: v for k, v in os.environ.items() if k != "ENGINE_TEST_SLOT_HELD"}
    return {**env, "ENGINE_TEST_SLOT_DIR": str(tmp_path / "slots"), "ENGINE_TEST_SLOTS": str(slots)}


def start(env, *command):
    return subprocess.Popen([sys.executable, TOOL, "--", *command], env=env)


def test_never_more_commands_than_slots(tmp_path):
    env = environment(tmp_path, 2)
    files = [tmp_path / f"{i}.txt" for i in range(4)]
    runs = [start(env, sys.executable, "-c", STAMP, str(f)) for f in files]
    assert [r.wait(timeout=60) for r in runs] == [0] * 4
    spans = [tuple(map(float, f.read_text().split())) for f in files]
    assert max(sum(a <= t < b for a, b in spans) for t, _ in spans) <= 2


def test_exit_code_is_kept_and_slot_is_released(tmp_path):
    env = environment(tmp_path, 1)
    assert start(env, sys.executable, "-c", "raise SystemExit(7)").wait(timeout=30) == 7
    assert start(env, sys.executable, "-c", "pass").wait(timeout=30) == 0


def test_nested_command_does_not_wait_for_its_own_slot(tmp_path):
    env = environment(tmp_path, 1)
    assert start(env, sys.executable, TOOL, "--", sys.executable, "-c", "raise SystemExit(3)").wait(timeout=30) == 3


def test_killed_owner_releases_the_slot(tmp_path):
    env = environment(tmp_path, 1)
    marker = tmp_path / "started.txt"
    owner = start(env, sys.executable, "-c", STAMP, str(marker))
    deadline = time.time() + 30
    while not marker.exists() and time.time() < deadline:
        time.sleep(0.05)
    assert marker.exists()
    owner.kill()
    owner.wait()
    assert start(env, sys.executable, "-c", "pass").wait(timeout=30) == 0


def test_invalid_input_is_refused(tmp_path):
    env = environment(tmp_path, 0)
    assert start(env, sys.executable, "-c", "pass").wait(timeout=30) == 2
    assert subprocess.run([sys.executable, TOOL], env=environment(tmp_path, 1)).returncode == 2
