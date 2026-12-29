"""The agent loop, and what each run costs."""
import re
import time
from functools import partial

from .controller import Controller
from .controller2 import Controller2
from .controller3 import Controller3
from .controller4 import Controller4
from .controller5 import Controller5
from .models import ContextFull
from .strategies import STRATEGIES
from .workspace import Workspace

# USD per million tokens: input, 5-minute cache write, cache read, output.
# Paid prices on 2026-12-26, from https://platform.claude.com/docs/en/about-claude/pricing
# and https://aistudio.google.com/docs/pricing. Gemini's free tier charges nothing;
# its paid price is used to compare strategies.
PRICES = {
    "gemini-3.5-flash-lite": (0.30, 0.30, 0.03, 2.50),
    "claude-haiku-5-5": (0.10, 0.125, 0.01, 0.50),
    "claude-sonnet-5-6": (2.00, 2.50, 0.10, 10.00),
    "claude-opus-5-6": (4.00, 5.00, 0.20, 20.00),
}
# Haiku 5.5 charges these rates for a request whose prompt is over 100k tokens.
HAIKU_LONG = (0.50, 0.625, 0.05, 2.50)

# High enough that a run normally ends because the agent is done, not because it is cut off.
MAX_TURNS = 30
CONTROLLERS = {"adaptive": Controller, "adaptive2": Controller2, "direct": Controller3,
               "lean": Controller4, "final": Controller5}

SYSTEM = (
    "You fix bugs in a Python package. You get a bug report from a user, whose guess about "
    "the cause may be wrong. Find the cause and make the smallest correct fix in the package. "
    "The package's tests are not available, so don't look for them. "
    "Use run_repro to check your fix. When it passes, stop and say in one sentence what was wrong. "
    "If you can't fix it with the files you can see, say so and stop."
)


def _tool(name, description, required=(), /, **props):
    return {"name": name, "description": description,
            "input_schema": {"type": "object", "properties": props, "required": list(required)}}


S, I = {"type": "string"}, {"type": "integer"}
TOOLS = {t["name"]: t for t in [
    _tool("list_files", "List the files you can see."),
    _tool("search", "Search all visible files with a Python regular expression.", ["pattern"], pattern=S),
    _tool("read_file", "Read a file, or lines start to end of it.", ["file"], file=S, start=I, end=I),
    _tool("edit_file", "Replace text that occurs exactly once in a file.", ["file", "old", "new"],
          file=S, old=S, new=S),
    _tool("run_repro", "Run the script that reproduces the bug."),
    _tool("lookup_symbol", "Get a function or class by name (or Class.method): its source, "
          "what calls it and what it calls.", ["name"], name=S),
]}


def request_cost(model, usage):
    """usage: dict with input, cache_write, cache_read, output token counts."""
    rates = PRICES[model]
    if model == "claude-haiku-5-5" and usage["input"] + usage["cache_write"] + usage["cache_read"] > 100_000:
        rates = HAIKU_LONG
    keys = ("input", "cache_write", "cache_read", "output")
    return sum(usage[k] * r for k, r in zip(keys, rates)) / 1e6


def run(task, strategy, model, max_turns=MAX_TURNS, show=False):
    """One attempt at one task. Returns a record for the results file."""
    started = time.time()
    total = dict.fromkeys(("input", "cache_write", "cache_read", "output"), 0)
    cost, calls, ended, turns = 0.0, [], "turn_limit", 0
    with Workspace(task) as ws:
        scope, names = STRATEGIES[strategy](ws, task.report)
        tools = [TOOLS[n] for n in names]
        controller = CONTROLLERS[strategy](ws, scope, task.report) if strategy in CONTROLLERS else None
        opening = controller.opening() if hasattr(controller, "opening") else ""
        messages = [{"role": "user", "content": [{"type": "text", "text": "Bug report:\n" + task.report + opening}]}]
        for _ in range(max_turns):
            if hasattr(controller, "trim"):
                controller.trim(messages)
            asked = time.time()
            try:
                content, stop, usage = model(SYSTEM, tools, messages)
            except ContextFull:
                ended = "context_full"
                break
            turns += 1
            for k in total:
                total[k] += usage[k]
            cost += request_cost(model.model, usage) if model.model in PRICES else 0.0
            uses = [b for b in content if b["type"] == "tool_use"]
            if show:
                doing = ", ".join(_brief(b) for b in uses) or "finished"
                print(f"    step {turns:2}  {time.time() - asked:4.0f}s  {doing}", flush=True)
            if stop != "tool_use" or not uses:
                ended = stop
                break
            messages.append({"role": "assistant", "content": content})
            results = []
            for b in uses:
                calls.append({"tool": b["name"], "input": b["input"]})
                args = _clean(b["input"])
                do = partial(_do, ws, scope, names, b["name"], args)
                results.append({"type": "tool_result", "tool_use_id": b["id"],
                                "content": controller.call(b["name"], args, do) if controller else do()})
            messages.append({"role": "user", "content": results})
            if getattr(controller, "stop", False):
                ended = "fixed" if controller.log[-1]["rule"] == "fixed" else "gave_up"
                break
        seconds = time.time() - started
        solved = ws.judge()
    return {"task": task.id, "kind": task.kind, "strategy": strategy, "model": model.model,
            "solved": solved, "cost_usd": cost, "tokens": total, "tool_calls": len(calls),
            "seconds": round(seconds, 1), "ended": ended,
            "turns": turns, "max_turns": max_turns,
            "controller": controller.log if controller else [], "scope": sorted(scope), "calls": calls}


def _clean(args):
    """Accept src/jinja2/filters.py, and a name with junk after it, as filters.py."""
    found = re.search(r"\w+\.py", str(args.get("file", "")))
    return {**args, "file": found.group()} if found else args


def _do(ws, scope, names, name, args, changed=None):
    return call_tool(ws, scope, names, name, changed or args)


def _brief(block):
    args = block["input"]
    detail = args.get("file") or args.get("pattern") or args.get("name") or ""
    return f"{block['name']} {str(detail)[:50]!a}" if detail else block["name"]


def call_tool(ws, scope, names, name, args):
    if name not in names:
        return f"There is no tool called {name!r}."
    try:
        return getattr(ws, name)(scope, **args) or "(empty)"
    except (TypeError, ValueError) as e:
        return f"Bad arguments: {e}"
