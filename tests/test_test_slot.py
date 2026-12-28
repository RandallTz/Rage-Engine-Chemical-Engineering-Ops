"""The shared test slot limits simultaneous commands and keeps their exit codes."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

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


def test_commands_start_in_order_of_arrival(tmp_path):
    env = environment(tmp_path, 1)
    log = tmp_path / "order.txt"
    code = "import sys,time;f=open(sys.argv[1],'a');f.write(sys.argv[2]);f.close();time.sleep(.3)"
    runs = [start(env, sys.executable, "-c", STAMP, str(tmp_path / "first.txt"))]
    time.sleep(1)
    for name in "abcd":
        runs.append(start(env, sys.executable, "-c", code, str(log), name))
        time.sleep(0.6)
    assert [r.wait(timeout=60) for r in runs] == [0] * 5
    assert log.read_text() == "abcd"


def test_light_lane_does_not_wait_for_heavy_commands(tmp_path):
    env = environment(tmp_path, 1)
    heavy = start(env, sys.executable, "-c", "import time;time.sleep(30)")
    time.sleep(1.5)
    try:
        light = subprocess.Popen([sys.executable, TOOL, "--light", "--", sys.executable, "-c", "pass"], env=env)
        assert light.wait(timeout=20) == 0
        assert heavy.poll() is None
    finally:
        heavy.kill()
        heavy.wait()


@pytest.mark.skipif(os.name != "nt", reason="the memory limit uses a Windows job")
def test_runaway_memory_fails_alone_and_children_end_with_their_owner(tmp_path):
    env = {**environment(tmp_path, 1), "ENGINE_TEST_MEMORY_GB": "0.3"}
    code = "import sys\ntry: bytearray(600*1024*1024)\nexcept MemoryError: sys.exit(9)"
    assert start(env, sys.executable, "-c", code).wait(timeout=30) == 9
    beat = tmp_path / "beat.txt"
    owner = start(env, sys.executable, "-c",
                  "import sys,time\nwhile True: open(sys.argv[1],'a').write('x'); time.sleep(.1)", str(beat))
    deadline = time.time() + 20
    while not beat.exists() and time.time() < deadline:
        time.sleep(0.05)
    owner.kill()
    owner.wait()
    time.sleep(1)
    size = beat.stat().st_size
    time.sleep(1)
    assert beat.stat().st_size == size


def test_long_light_command_is_ended_with_its_children(tmp_path):
    env = {**environment(tmp_path, 1), "ENGINE_TEST_LIGHT_MINUTES": "0.05", "ENGINE_TEST_LIGHT_SLOTS": "1"}
    marker = tmp_path / "child.txt"
    child = f"import time;time.sleep(8);open({str(marker)!r},'w').close()"
    parent = f"import subprocess,sys;subprocess.run([sys.executable,'-c',{child!r}])"
    run = subprocess.run([sys.executable, TOOL, "--light", "--", sys.executable, "-c", parent],
                         env=env, capture_output=True, text=True, timeout=30)
    assert run.returncode == 124 and "without --light" in run.stderr
    time.sleep(7)
    assert not marker.exists()
    assert start(env, sys.executable, "-c", "import time;time.sleep(4)").wait(timeout=30) == 0
