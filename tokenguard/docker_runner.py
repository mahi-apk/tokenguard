"""Run Python in a locked-down Docker container: no network, no keys, nothing writable but /tmp."""
import subprocess
import uuid
from pathlib import Path

from .models import Stop

IMAGE = "tokenguard-runner:1.0"

# Some of Jinja's tests write files, so they run from a writable copy.
COPY_TESTS = """import os, shutil, sys
shutil.copytree("/work/tests", "/tmp/tests")
os.chdir("/tmp")
os.execv(sys.executable, [sys.executable, *sys.argv[1:]])
"""


def ready():
    """Stop with instructions unless Docker is running and the image exists."""
    try:
        p = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, timeout=60)
        if p.returncode == 0:
            return
    except (OSError, subprocess.TimeoutExpired):
        pass
    raise SystemExit(
        "Docker isn't ready. Start Docker Desktop and wait until it says it is running.\n"
        f"The first time, also run: docker build -t {IMAGE} .\n"
        "To run the AI's code directly on this computer instead, add --no-docker.")


def run_python(args, src, cwd, timeout):
    name = f"tokenguard-{uuid.uuid4().hex[:12]}"
    if args[:2] == ["-m", "pytest"]:
        args = ["-c", COPY_TESTS, *args]
    command = [
        "docker", "run", "--rm", "--pull", "never", "--name", name,
        "--network", "none", "--memory", "1g", "--memory-swap", "1g", "--cpus", "2",
        "--pids-limit", "128", "--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=128m",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--mount", f"type=bind,source={Path(src).resolve()},target=/workspace/src,readonly",
        "--mount", f"type=bind,source={Path(cwd).resolve()},target=/work,readonly",
        "--workdir", "/work", IMAGE, *args]
    try:
        p = subprocess.run(command, timeout=timeout, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30)
        return False, f"Timed out after {timeout} seconds."
    except OSError as e:
        raise Stop(f"Docker could not start: {e}") from None
    # 125 means Docker itself failed. That must never be scored as a wrong fix.
    if p.returncode == 125:
        raise Stop(f"Docker failed: {p.stdout[-600:]}")
    return p.returncode == 0, p.stdout[-4000:]
