"""Commands: check, run, report."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from . import __version__, agent, docker_runner, workspace
from .models import Stop, connect
from .strategies import DEFAULT, STRATEGIES, rank_files
from .tasks import TASKS
from .tasks_new import NEW_TASKS
from .workspace import Workspace, setup

RESULTS = Path("runs/results.jsonl")


class Oracle:
    """A stand-in for the model that already knows the fix. Uses no API."""
    model = "oracle"

    def __init__(self, task):
        steps = [("edit_file", {"file": task.file, "old": task.new, "new": task.old}), ("run_repro", {})]
        self.steps = iter(steps)

    def __call__(self, system, tools, messages):
        usage = {"input": 0, "cache_write": 0, "cache_read": 0, "output": 0}
        step = next(self.steps, None)
        if step is None:
            return [{"type": "text", "text": "Done."}], "end_turn", usage
        return [{"type": "tool_use", "id": "x", "name": step[0], "input": step[1]}], "tool_use", usage


def check(tasks):
    """Test the setup itself, without a model or an API key."""
    bad = 0
    ceiling = defaultdict(int)
    print(f"{'task':24}{'kind':12}{'clean':7}{'planted':9}" + "".join(f"{s:10}" for s in STRATEGIES) + "file rank")
    for t in tasks:
        with Workspace(t, planted=False) as ws:
            clean = ws.judge()
        with Workspace(t) as ws:
            planted = ws.judge()
            rank = rank_files(ws, t.report).index(t.file) + 1
        reach = {s: agent.run(t, s, Oracle(t))["solved"] for s in STRATEGIES}
        for s, ok in reach.items():
            ceiling[s] += ok
        bad += not clean or planted or not (reach["plain"] and reach["graph"])
        print(f"{t.id:24}{t.kind:12}{'pass' if clean else 'FAIL':7}{'PASS' if planted else 'fail':9}"
              + "".join(f"{'yes' if ok else 'no':10}" for ok in reach.values()) + str(rank))
    print("\nTasks each strategy could solve if the model already knew the fix: "
          + ", ".join(f"{s} {n}/{len(tasks)}" for s, n in ceiling.items()))
    if bad:
        raise SystemExit(f"{bad} task(s) are not set up correctly.")
    print("Setup is correct.")


def load(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run_all(args, tasks):
    chosen = [t for t in tasks if not args.task or t.id in args.task]
    if not chosen:
        raise SystemExit("No task has that name.")
    done = load(args.out)
    seen = {(r["model"], r.get("max_turns"), r["rep"], r["task"], r["strategy"]) for r in done}
    spent = 0.0
    model = connect(args.model)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    # Strategies are innermost, so stopping early still leaves a fair comparison.
    for rep in range(1, args.reps + 1):
        for t in chosen:
            for s in args.strategy or DEFAULT:
                if (args.model, args.max_turns, rep, t.id, s) in seen:
                    continue
                if not model.free and spent >= args.max_usd:
                    print(f"Stopped at ${spent:.3f} (limit ${args.max_usd}). Run again to continue.")
                    return
                print(f"rep {rep}  {t.id}  {s}: running", flush=True)
                try:
                    r = {"rep": rep, **agent.run(t, s, model, args.max_turns, show=True)}
                except Stop as e:
                    print(f"Stopped: {e}")
                    return
                spent += r["cost_usd"]
                with args.out.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(r) + "\n")
                print(f"rep {rep}  {t.id:24}{s:10}{'solved' if r['solved'] else 'failed':8}"
                      f"{sum(r['tokens'].values()):>9,} tokens  {r['turns']} steps  {r['seconds']}s"
                      + {"turn_limit": "  CUT OFF", "context_full": "  MEMORY FULL", "gave_up": "  GAVE UP"}.get(r["ended"], ""), flush=True)
    print("Finished." if model.free else f"Finished. This session cost ${spent:.3f}.")
    report(args.out)


def report(path):
    rows = load(path)
    if not rows:
        raise SystemExit(f"No results in {path}.")
    for model, limit in dict.fromkeys((r["model"], r.get("max_turns")) for r in rows):
        mine = [r for r in rows if (r["model"], r.get("max_turns")) == (model, limit)]
        # Compare only task repeats that every strategy present has finished.
        present = [s for s in STRATEGIES if any(r["strategy"] == s for r in mine)]
        have = defaultdict(set)
        for r in mine:
            have[(r["rep"], r["task"])].add(r["strategy"])
        full = [r for r in mine if have[(r["rep"], r["task"])] == set(present)]
        kinds = list(dict.fromkeys(t.kind for t in TASKS))
        print(f"\n{model}, step limit {limit or 'not recorded'}: {len(full)} runs compared, {len(mine) - len(full)} incomplete left out")
        print(f"{'strategy':10}{'solved':>9}{'tokens/solved':>15}{'$/solved':>10}{'tokens/run':>12}{'calls/run':>11}{'cut off':>9}  "
              + "".join(f"{k:>12}" for k in kinds))
        for s in present:
            rs = [r for r in full if r["strategy"] == s]
            if not rs:
                continue
            solved, cost, n = sum(r["solved"] for r in rs), sum(r["cost_usd"] for r in rs), len(rs)
            tokens = sum(sum(r["tokens"].values()) for r in rs)
            by = [[r["solved"] for r in rs if r["kind"] == k] for k in kinds]
            print(f"{s:10}{f'{solved}/{n}':>9}{f'{tokens / solved:,.0f}' if solved else 'none':>15}"
                  f"{f'{cost / solved:.4f}' if solved else 'none':>10}{tokens / n:>12,.0f}{sum(r['tool_calls'] for r in rs) / n:>11.1f}{f'{sum(r["ended"] == "turn_limit" for r in rs)}/{n}':>9}  "
                  + "".join(f"{f'{sum(b)}/{len(b)}' if b else '-':>12}" for b in by))
        cut = sum(r["ended"] == "turn_limit" for r in full)
        if cut > len(full) / 5:
            print(f"WARNING: {cut} of {len(full)} runs were cut off by the step limit. "
                  "These scores measure the limit more than the strategies.")
        filled = sum(r["ended"] == "context_full" for r in full)
        if filled:
            print(f"{filled} of {len(full)} runs filled the model's context window and ended there.")
        lookups = [any(c["tool"] == "lookup_symbol" for c in r["calls"]) for r in full if r["strategy"] == "graph"]
        if lookups:
            print(f"The code map was used in {sum(lookups)} of {len(lookups)} graph runs. "
                  "Without it, graph is the same as plain.")
        for s in ("adaptive", "adaptive2", "direct", "final"):
            guided = [r["controller"] for r in full if r["strategy"] == s]
            if guided:
                lost = sum(any(e["rule"] == "lost" for e in log) for log in guided)
                print(f"The controller found the agent lost in {lost} of {len(guided)} {s} runs.")
    print("\nThe two 'solved' costs include tokens used by failed runs. Dollars are at paid prices, "
          "even if you used a free tier\n(0 means no price is known). With ten tasks, treat small "
          "differences as noise.")


def main():
    p = argparse.ArgumentParser(prog="python -m tokenguard")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="test the setup without an API key")
    r = sub.add_parser("run", help="run the experiment")
    r.add_argument("--model", default="gemini-3.5-flash-lite",
                   help="gemini-..., claude-..., or the name of an Ollama model")
    r.add_argument("--reps", type=int, default=1)
    r.add_argument("--max-turns", type=int, default=agent.MAX_TURNS, help="steps allowed per run")
    r.add_argument("--max-usd", type=float, default=1.0, help="Claude only: stop starting runs past this spend")
    r.add_argument("--task", action="append", help="only this task; repeatable")
    r.add_argument("--strategy", action="append", choices=STRATEGIES)
    r.add_argument("--out", type=Path, default=RESULTS)
    q = sub.add_parser("report", help="summarise saved results")
    q.add_argument("--out", type=Path, default=RESULTS)
    for each in (c, r):
        each.add_argument("--set", choices=["first", "new"], default="first",
                          help="first: the ten bugs used for development; new: the ten for the final test")
        each.add_argument("--no-docker", action="store_true",
                          help="run the AI's code directly on this computer")
    args = p.parse_args()
    if args.cmd == "report":
        return report(args.out)
    workspace.USE_DOCKER = not args.no_docker
    if workspace.USE_DOCKER:
        docker_runner.ready()
    print(f"TokenGuard {__version__}. Code runs {'on this computer' if args.no_docker else 'in Docker'}.")
    setup()
    try:
        tasks = NEW_TASKS if args.set == "new" else TASKS
        check(tasks) if args.cmd == "check" else run_all(args, tasks)
    except Stop as e:
        raise SystemExit(f"Stopped: {e}") from None


if __name__ == "__main__":
    main()
