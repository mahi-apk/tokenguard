"""The second controller. controller.py stays frozen so the two can be compared.

What it adds, and the 2026-12-26 log that suggested it:

1. Evidence first: run the bug's script before the agent starts, record which functions
   really ran, leave out those that an ordinary working script also uses, and list the
   ones that best match the report. (Lost runs never ran the
   script, or ran it late, and searched the part that the reporter blamed.)
2. Pages: a read returns at most PAGE lines. (One whole-file read was carried through
   every later step.)
3. Overlap: lines that were already shown are not sent again.
4. Missing files: say that the bug's script is not a file. (Agents looked for repro.py.)
5. Give up: stop after GIVE_UP calls without a fix.

It never hides files.
"""
import ast
import json

from .strategies import bm25, words
from .workspace import ORDINARY

PAGE = 200
PATIENCE, AGAIN, GIVE_UP = 10, 8, 24
SUGGEST = 15
REPEATABLE = {"list_files", "search", "lookup_symbol"}


class Controller2:
    def __init__(self, ws, scope, report):
        self.ws, self.scope, self.report = ws, scope, report
        self.calls = self.idle = 0
        self.next_check = PATIENCE
        self.answers, self.shown = {}, {}   # since the last edit
        self.opened = set()                 # (file, line) ever shown
        self.stop = False
        self.log = []

    def opening(self):
        """Added to the bug report before the first step."""
        outcome, self.ranked = suspects(self.ws, self.scope, self.report)
        top = self.ranked[:SUGGEST]
        self.log.append({"call": 0, "rule": "evidence", "functions": [_label(f) for f in top]})
        return (f"\n\n[Controller] The bug's script says:\n{outcome}\n"
                "These functions ran during it, are not part of every ordinary use, and match the report best:\n"
                + "\n".join(f"- {_label(f)}" for f in top)
                + "\nThis is a place to start, not a limit. The reporter's guess may be wrong.")

    def call(self, name, args, do):
        self.calls += 1
        self.idle += 1
        result = self._read(args, do) if name == "read_file" else self._other(name, args, do)
        if name == "edit_file" and result == "Changed.":
            self.idle, self.next_check = 0, PATIENCE
            self.answers.clear()
            self.shown.clear()
        if self.idle >= GIVE_UP:
            self.log.append({"call": self.calls, "rule": "give_up"})
            self.stop = True
        elif self.idle >= self.next_check:
            self.next_check += AGAIN
            result += "\n\n" + self._step_in()
        return result

    def _other(self, name, args, do):
        key = (name, json.dumps(args, sort_keys=True))
        if name in REPEATABLE and key in self.answers:
            self.log.append({"call": self.calls, "rule": "repeat"})
            return f"Same request as your tool call {self.answers[key]}, and nothing has changed since. Use that answer."
        self.answers[key] = self.calls
        return do()

    def _read(self, args, do):
        file = args.get("file")
        if file not in self.scope:
            return do() + " The bug's script is not a file: use run_repro to run it."
        try:
            total = len(self.ws.text(file).splitlines())
            start = max(1, int(args.get("start") or 1))
            wanted = min(total, int(args.get("end") or total))
        except (TypeError, ValueError):
            return do()
        end = min(wanted, start + PAGE - 1)
        lines = set(range(start, end + 1))
        seen = self.shown.setdefault(file, set())
        if lines and lines <= seen:
            self.log.append({"call": self.calls, "rule": "overlap"})
            return f"You have already been shown lines {start} to {end} of {file}, and nothing has changed since."
        seen |= lines
        self.opened |= {(file, n) for n in lines}
        result = do({"file": file, "start": start, "end": end})
        if end < wanted:
            self.log.append({"call": self.calls, "rule": "page"})
            result += (f"\n[Controller] Lines {start} to {end} of {total}. Use search to find the right place, "
                       f"or read on from line {end + 1}.")
        return result

    def _step_in(self):
        outcome = self.ws.run_repro()
        if outcome == "PASSED":
            self.log.append({"call": self.calls, "rule": "done"})
            return "[Controller] The bug's script passes now. If your fix is complete, stop."
        new = [f for f in self.ranked if (f["file"], f["line"]) not in self.opened][:3]
        self.log.append({"call": self.calls, "rule": "lost", "functions": [_label(f) for f in new]})
        text = f"[Controller] {self.idle} tool calls without a fix. "
        if new:
            text += "You haven't read these functions, which ran during the failure: " + ", ".join(map(_label, new)) + ". "
        return text + "Pick the most likely cause, make an edit, and check it with run_repro."


def _label(f):
    return f"{f['file']} lines {f['line']}-{f['end']}: {f['name']}"


def suspects(ws, scope, report):
    """The script's output, and the functions that ran, most suspicious first.

    Functions that also run when an ordinary script works go to the end.
    """
    outcome, ran = ws.trace(ws.task.repro)
    _, ordinary = ws.trace(ORDINARY)
    functions = []
    for file in sorted(scope):
        text = ws.text(file)
        lines = text.splitlines()
        for node, owner in ws.definitions(ast.parse(text)):
            first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            if not isinstance(node, ast.ClassDef) and (file, first) in ran:
                functions.append({"file": file, "line": node.lineno, "end": node.end_lineno,
                                  "name": owner + node.name, "ordinary": (file, first) in ordinary,
                                  "text": owner + node.name + "\n" + "\n".join(lines[first - 1:node.end_lineno])})
    scores = bm25(words(report + "\n" + outcome), [words(f["text"]) for f in functions])
    order = sorted(range(len(functions)), key=lambda i: (functions[i]["ordinary"], -scores[i], i))
    return outcome, [functions[i] for i in order]
