"""Lean: plain, but old tool output is forgotten and long search results are cut.

Every step sends the whole conversation again, so text that is no longer needed is paid for
over and over. Published work reports large savings from dropping old tool output
(arXiv 2508.21433), and also that this can break the provider's prompt cache and so cost
more money while using fewer tokens (arXiv 2607.02911). Two rules follow:

1. Forget in batches: when KEEP + BATCH outputs are held, clear the oldest BATCH at once.
   Between batches the conversation only grows at the end, which keeps the cache useful.
2. Cut on arrival: a search returns at most MATCHES lines. This never touches the cache.

Nothing is lost for good: the agent can ask for anything again.
"""
KEEP, BATCH, MATCHES = 5, 5, 20
SHORT = 200     # outputs up to this many characters are always kept
GONE = "[Old output removed to save space. Ask again if you need it.]"


class Controller4:
    def __init__(self, ws, scope, report):
        self.calls, self.cleared, self.log = 0, 0, []

    def call(self, name, args, do):
        self.calls += 1
        result = do()
        lines = result.split("\n")
        if name == "search" and len(lines) > MATCHES:
            self.log.append({"call": self.calls, "rule": "cut", "lines": len(lines)})
            result = "\n".join(lines[:MATCHES]) + "\n... more matches. Use a narrower pattern."
        return result

    def trim(self, messages):
        """Called before each request. Clears old tool output in place."""
        turns = [m["content"] for m in messages if m["content"][0]["type"] == "tool_result"]
        if len(turns) - self.cleared < KEEP + BATCH:
            return
        old = turns[self.cleared:self.cleared + BATCH]
        self.cleared += BATCH
        saved = 0
        for block in (b for turn in old for b in turn):
            if len(block["content"]) > SHORT:
                saved += len(block["content"]) - len(GONE)
                block["content"] = GONE
        self.log.append({"call": self.calls, "rule": "forget", "characters": saved})
