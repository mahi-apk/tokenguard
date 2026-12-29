"""Direct: give the agent the likely code at once, so that an easy bug takes one request.

In an agent, every step sends the whole conversation again. So the cheapest step is the one
that never happens. This controller keeps the rules of controller2.py and adds two:

1. Code first: the bug report arrives with the source of the most suspicious functions,
   up to BUDGET characters. The agent can edit straight away.
2. Check and stop: after each edit the controller runs the bug's script itself. If it
   passes, the run ends there, with no extra steps to run the script and say so.

Nothing decides in advance whether a bug is easy. If the first fix fails, or the code
shown isn't enough, the agent carries on searching as usual.
"""
from .controller2 import Controller2, _label, suspects

BUDGET = 12000


class Controller3(Controller2):
    def opening(self):
        outcome, self.ranked = suspects(self.ws, self.scope, self.report)
        code, left, labels = [], BUDGET, []
        for f in self.ranked:
            lines = self.ws.text(f["file"]).splitlines()[f["line"] - 1:f["end"]]
            block = f"### {_label(f)}\n" + "\n".join(lines) + "\n"
            if len(block) > left:
                continue
            left -= len(block)
            code.append(block)
            labels.append(_label(f))
            numbers = set(range(f["line"], f["end"] + 1))
            self.shown.setdefault(f["file"], set()).update(numbers)
            self.opened |= {(f["file"], n) for n in numbers}
        self.log.append({"call": 0, "rule": "evidence", "functions": labels})
        return (f"\n\n[Controller] The bug's script says:\n{outcome}\n\n"
                "The code below ran during it and is the most suspicious, best match first. "
                "The reporter's guess may be wrong.\n\n" + "\n".join(code)
                + "\nIf you can see the cause, call edit_file now. The script is run for you after each edit. "
                "If you can't, search the other files.")

    def call(self, name, args, do):
        result = super().call(name, args, do)
        if name == "edit_file" and result.startswith("Changed."):
            outcome = self.ws.run_repro()
            if outcome == "PASSED":
                self.log.append({"call": self.calls, "rule": "fixed"})
                self.stop = True
            result += f" The bug's script says:\n{outcome}"
        return result
