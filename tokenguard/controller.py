"""The controller: let the agent search normally and step in only when it is lost.

It never hides files. It has two rules:

1. Repeat: asking for something it already has gets a short pointer, not the text again.
2. Lost: after PATIENCE tool calls without a successful edit, the controller runs the
   bug's script itself and names the best-matching files that the agent hasn't opened.
   It checks again every AGAIN calls.

PATIENCE comes from the first Gemini runs on 2026-12-26: every plain run that solved its
task had made an edit by call 8. Fixed before the harder tasks were run.
"""
import json

from .strategies import rank_files

PATIENCE = 10
AGAIN = 8
SUGGEST = 3
REPEATABLE = {"list_files", "search", "read_file", "lookup_symbol"}


class Controller:
    def __init__(self, ws, scope, report):
        self.ws, self.scope, self.report = ws, scope, report
        self.calls = 0
        self.idle = 0           # calls since the last successful edit
        self.next_check = PATIENCE
        self.answers = {}       # request -> call number, since the last edit
        self.opened, self.suggested = set(), set()
        self.log = []

    def call(self, name, args, do):
        """Run one tool call through the rules. `do` performs the real call."""
        self.calls += 1
        self.idle += 1
        key = (name, json.dumps(args, sort_keys=True))
        if name in REPEATABLE and key in self.answers:
            self.log.append({"call": self.calls, "rule": "repeat"})
            result = f"Same request as your tool call {self.answers[key]}, and nothing has changed since. Use that answer."
        else:
            result = do()
            self.answers[key] = self.calls
        if name == "read_file":
            self.opened.add(args.get("file"))
        if name == "edit_file" and result == "Changed.":
            self.idle, self.next_check = 0, PATIENCE
            self.answers.clear()
        if self.idle >= self.next_check:
            self.next_check += AGAIN
            result += "\n\n" + self._step_in()
        return result

    def _step_in(self):
        outcome = self.ws.run_repro()
        if outcome == "PASSED":
            self.log.append({"call": self.calls, "rule": "done"})
            return "[Controller] The bug's script passes now. If your fix is complete, stop."
        new = [f for f in rank_files(self.ws, self.report + "\n" + outcome)
               if f in self.scope and f not in self.opened | self.suggested][:SUGGEST]
        self.suggested.update(new)
        self.log.append({"call": self.calls, "rule": "lost", "files": new})
        text = (f"[Controller] {self.idle} tool calls without a fix. The bug's script says:\n{outcome.strip()}\n"
                "The reporter's guess about the cause may be wrong. ")
        if new:
            text += "Files you haven't opened that may matter: " + ", ".join(new) + ". "
        return text + "Follow what the failing code really calls, then try a fix."
