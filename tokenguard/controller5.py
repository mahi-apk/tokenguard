"""Final: the parts of the earlier controllers that the 2026-12-28 Gemini results support.

From controller3.py: start with the likely code, check each edit, stop when it is fixed.
From controller4.py: forget old output in batches, and cut long search results.
From controller2.py: give up after 24 calls without a fix.
Changed: a short read is always answered, even if the lines were shown before. Refusing it
only made the agent ask again. The code sent at the start is forgotten with the first batch.
"""
from .controller3 import Controller3
from .controller4 import Controller4

SHORT_READ = 60


class Controller5(Controller3):
    def __init__(self, ws, scope, report):
        super().__init__(ws, scope, report)
        self.memory = Controller4(ws, scope, report)
        self.memory.log = self.log

    def _read(self, args, do):
        try:
            short = int(args["end"]) - int(args.get("start") or 1) < SHORT_READ
        except (KeyError, TypeError, ValueError):
            short = False
        if short:
            self.shown.pop(args.get("file"), None)
        return super()._read(args, do)

    def _other(self, name, args, do):
        self.memory.calls = self.calls - 1
        return self.memory.call(name, args, lambda: super(Controller5, self)._other(name, args, do))

    def trim(self, messages):
        before = self.memory.cleared
        self.memory.calls = self.calls
        self.memory.trim(messages)
        if self.memory.cleared > before:
            # What was cleared can be asked for again.
            self.shown.clear()
            self.answers.clear()
            first = messages[0]["content"][0]
            if "\n### " in first["text"]:
                start, rest = first["text"].split("\n### ", 1)
                first["text"] = start + "\n[Code removed to save space. Read the files again if you need it.]\n" \
                    + rest[rest.index("\nIf you can see the cause"):]
