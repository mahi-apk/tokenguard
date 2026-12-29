"""The code under test: download, plant a bug, tools for the agent, and judging."""
import ast
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from . import docker_runner

DATA = Path(__file__).resolve().parent.parent / ".data"
CLEAN = DATA / "jinja2-3.1.6"
SHA256 = "0137fb05990d35f1275a587e9aee6d56da821fc83491a0fb838183be43f66d6d"
MAX_CHARS = 60_000
USE_DOCKER = True


def setup():
    """Download Jinja's source once and check it against a pinned hash."""
    if CLEAN.exists():
        return
    with urllib.request.urlopen("https://pypi.org/pypi/jinja2/3.1.6/json", timeout=60) as r:
        url = next(u["url"] for u in json.load(r)["urls"] if u["packagetype"] == "sdist")
    with urllib.request.urlopen(url, timeout=60) as r:
        blob = r.read()
    if hashlib.sha256(blob).hexdigest() != SHA256:
        raise SystemExit("The Jinja download does not match its expected hash. Stopping.")
    DATA.mkdir(exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(blob)) as tar:
        tar.extractall(DATA, filter="data")


def run_python(args, src, cwd, timeout):
    """Run Python against `src`. Keys and tokens are kept out of its environment."""
    if USE_DOCKER:
        return docker_runner.run_python(args, src, cwd, timeout)
    secret = re.compile("KEY|TOKEN|SECRET|PASSWORD", re.I)
    env = {k: v for k, v in os.environ.items() if not secret.search(k)}
    env.update(PYTHONPATH=str(src), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    try:
        p = subprocess.run([sys.executable, *args], cwd=cwd, env=env, timeout=timeout,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           encoding="utf-8", errors="replace")
        return p.returncode == 0, p.stdout[-4000:]
    except subprocess.TimeoutExpired:
        return False, f"Timed out after {timeout} seconds."


# Records which package functions run, then prints them after the script's own output.
TRACER = """import os, sys, traceback
import jinja2
root, ran = os.path.dirname(jinja2.__file__), set()
def note(frame, event, arg):
    code = frame.f_code
    if event == "call" and os.path.dirname(code.co_filename) == root:
        ran.add((os.path.basename(code.co_filename), code.co_firstlineno))
sys.setprofile(note)
failed = False
try:
    exec(compile(sys.argv[1], "<bug script>", "exec"), {"__name__": "__main__"})
except BaseException:
    sys.setprofile(None)
    failed = True
    print(traceback.format_exc(limit=-1))
sys.setprofile(None)
by_file = {}
for name, line in sorted(ran):
    by_file.setdefault(name, []).append(str(line))
print("\\nTRACE " + ";".join(n + ":" + ",".join(v) for n, v in by_file.items()))
sys.exit(failed)
"""


# The most ordinary use of the package. What it runs is unlikely to be what is special about a bug.
ORDINARY = 'from jinja2 import Environment\nEnvironment().from_string("{{ x }}").render(x=1)\n'


class Workspace:
    """A throwaway copy of the source with one bug planted.

    The agent sees only src/jinja2. The upstream tests stay outside it.
    """

    def __init__(self, task, planted=True):
        self.task = task
        self.tmp = Path(tempfile.mkdtemp(prefix="tokenguard-"))
        self.src = self.tmp / "src"
        self.pkg = self.src / "jinja2"
        shutil.copytree(CLEAN / "src", self.src, ignore=shutil.ignore_patterns("__pycache__"))
        if planted:
            self._replace(task.file, task.old, task.new)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def files(self):
        return sorted(p.name for p in self.pkg.glob("*.py"))

    def text(self, name):
        return (self.pkg / name).read_text(encoding="utf-8")

    def _replace(self, name, old, new):
        text = self.text(name)
        if text.count(old) != 1:
            raise ValueError(f"old text must occur exactly once in {name}; found {text.count(old)}")
        (self.pkg / name).write_text(text.replace(old, new), encoding="utf-8", newline="\n")

    # Tools. `scope` is the set of file names the strategy allows.

    def list_files(self, scope):
        return "\n".join(f"{n} ({len(self.text(n).splitlines())} lines)" for n in sorted(scope))

    def search(self, scope, pattern):
        try:
            rx = re.compile(pattern)
        except re.error as e:
            return f"Bad regular expression: {e}"
        hits = [f"{n}:{i}: {line.strip()[:200]}" for n in sorted(scope)
                for i, line in enumerate(self.text(n).splitlines(), 1) if rx.search(line)]
        more = f"\n... {len(hits) - 80} more matches" if len(hits) > 80 else ""
        return "\n".join(hits[:80]) + more or "No matches."

    def read_file(self, scope, file, start=1, end=None):
        if file not in scope:
            return self._refuse(file)
        lines = self.text(file).splitlines()
        start, end = max(1, int(start)), int(end) if end else None
        out = "\n".join(f"{i}\t{s}" for i, s in enumerate(lines[start - 1:end], start))
        return out[:MAX_CHARS] + ("\n... cut" if len(out) > MAX_CHARS else "")

    def edit_file(self, scope, file, old, new):
        if file not in scope:
            return self._refuse(file)
        try:
            self._replace(file, old, new)
        except ValueError as e:
            return f"Not changed: {e}"
        return "Changed."

    def run_repro(self, scope=None):
        ok, out = run_python(["-c", self.task.repro], self.src, self.tmp, 30)
        return "PASSED" if ok else f"FAILED\n{out}"

    def trace(self, script):
        """Run a script. Returns its output and the {(file, first line)} that ran."""
        ok, out = run_python(["-c", TRACER, script], self.src, self.tmp, 60)
        said, _, trace = out.rpartition("\nTRACE ")
        ran = {(part.split(":")[0], int(n)) for part in trace.strip().split(";") if ":" in part
               for n in part.split(":")[1].split(",")}
        return "PASSED" if ok else "FAILED\n" + (said or out).strip()[-1500:], ran

    @staticmethod
    def definitions(tree):
        return _definitions(tree)

    def lookup_symbol(self, scope, name):
        """Definitions of a function or class, who calls it, and what it calls."""
        defs, callers = [], []
        for file in sorted(scope):
            text = self.text(file)
            lines = text.splitlines()
            try:
                tree = ast.parse(text)
            except SyntaxError as e:
                defs.append(f"{file}: cannot parse, {e}")
                continue
            for node, owner in _definitions(tree):
                full = f"{owner}{node.name}"
                if name in (node.name, full):
                    body = "\n".join(lines[node.lineno - 1:node.end_lineno][:150])
                    calls = ", ".join(sorted(_calls(node))) or "nothing"
                    defs.append(f"## {file}:{node.lineno} {full}\n{body}\nCalls: {calls}")
                if not isinstance(node, ast.ClassDef) and name.split(".")[-1] in _calls(node):
                    callers.append(f"{file}:{node.lineno} {full}")
        if not defs and not callers:
            return f"No function or class called {name!r}."
        return ("\n\n".join(defs) + "\n\nCalled by:\n" + ("\n".join(callers[:40]) or "nothing"))[:MAX_CHARS]

    @staticmethod
    def _refuse(file):
        return f"{file!r} does not exist or is outside the allowed files."

    def judge(self):
        """Fixed only if the repro passes and the project's own tests still pass."""
        ok, _ = run_python(["-c", self.task.repro], self.src, self.tmp, 30)
        if not ok:
            return False
        ok, _ = run_python(["-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "tests"],
                           self.src, CLEAN, 180)
        return ok


def _definitions(tree, owner=""):
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node, owner
            yield from _definitions(node, f"{owner}{node.name}.")
        else:
            yield from _definitions(node, owner)


def _calls(node):
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            if isinstance(n.func, ast.Name):
                out.add(n.func.id)
            elif isinstance(n.func, ast.Attribute):
                out.add(n.func.attr)
    return out
