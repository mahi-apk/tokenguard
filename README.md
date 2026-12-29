# TokenGuard

**Can a controller make an AI coding agent cheaper without making it worse at fixing bugs?**

In this experiment, no. The final version used 33% fewer tokens, but it cost almost the same and fixed fewer bugs. It did not pass the test that was set for it in advance.

![Bugs fixed, tokens and cost: plain agent against TokenGuard](results.png)

## The final test

Ten planted bugs that no strategy had been tuned on, two runs each, with Gemini 3.5 Flash-Lite.

| | Plain agent | TokenGuard (`final`) | Pass mark | Result |
|---|---|---|---|---|
| Bugs fixed | 14 of 20 | 12 of 20 | at least as many | **not met** |
| Tokens | 1,795,162 | 1,193,950 (33% less) | at least 20% less | met |
| Cost at paid prices | $0.293 | $0.290 (1% less) | at least 20% less | **not met** |

The pass mark was written down on 28 December 2026, before the first run. All three parts had to be met.

With 20 runs each, the gap of two bugs could easily be chance. So this does not show that TokenGuard makes an agent worse. It shows no evidence that it makes one better.

## What I learned

**Fewer tokens is not the same as less money.** AI services charge much less for text they have just seen. Deleting old text from the conversation loses that discount. The plain agent sent 1,012,264 tokens at the discounted rate, and TokenGuard only 342,345. TokenGuard paid the full rate for more text than the plain agent did.

**Restricting what the agent can see was the worst idea.** Showing it only the two best-matching files fixed 4 of 10 bugs, against 8 of 10 for the plain agent.

**Wasted runs are the real cost.** In the first set of bugs, 68% of the plain agent's tokens went on two bugs that it never fixed.

**Forgetting has a price.** On `slice-fill`, TokenGuard failed both times and the plain agent succeeded both times. In the first of those runs, the agent replaced the original line with a wrong fix and never got back to it.

**The test setup can decide the result.** Two mistakes nearly gave false conclusions. A limit of 10 steps cut off almost every early run. Later, a tool rejected `src/jinja2/filters.py` because it expected `filters.py`, which hurt one strategy in 5 of its 10 runs.

## The strategies

First set of ten bugs, one run each. These bugs were used for development.

| Strategy | What it does | Fixed | Tokens | Cost |
|---|---|---|---|---|
| `plain` | Every file, ordinary search | 8 of 10 | 544,293 | $0.107 |
| `narrow` | Only the 2 files that best match the report | 4 of 10 | 852,230 | $0.151 |
| `graph` | Adds a lookup of definitions, callers and callees | 7 of 10 | 738,409 | $0.133 |
| `adaptive` | Steps in when the agent repeats itself or seems lost | 7 of 9 | 721,822 | $0.124 |
| `direct` | Starts with the code that ran during the bug, and stops once it is fixed | 8 of 10 | 833,503 | $0.122 |
| `lean` | Forgets old tool output in batches | 7 of 10 | 390,788 | $0.112 |

`final` combines `direct` and `lean`. `adaptive` is missing one run. `adaptive2` was a step on the way to `direct` and was not tested on Gemini. These runs came before the file name fix, so don't compare them with the final test.

## How it works

1. A bug is planted in a fresh copy of [Jinja](https://github.com/pallets/jinja) 3.1.6, about 14,400 lines of Python.
2. The agent gets a bug report. Some reports blame the wrong part of the code, as real users do.
3. It can list, search, read and edit files, and run a script that shows the bug.
4. A bug counts as fixed only if that script passes **and** all of Jinja's own tests still pass. The agent can't see those tests.
5. Every step, token and cost is saved in `runs/`.

The AI's code runs in a Docker container with no network and no keys.

## Limits

- One small AI model, one project, and one-line planted bugs. Stronger models and real bugs may behave differently.
- Twenty runs for each side only show large differences.
- Six plain runs and four TokenGuard runs reached the 30-step limit.
- The model has probably seen Jinja's source code in training.
- Costs are worked out from paid prices on 26 December 2026. The runs used the free tier.

## Run it yourself

You need Python 3.12 or later and Docker Desktop.

```
python -m venv .venv
.venv\Scripts\activate           # Mac or Linux: source .venv/bin/activate
pip install -r requirements.txt
docker build -t tokenguard-runner:1.0 .
python -m tokenguard check --set new
```

`check` needs no API key. It proves that every bug breaks the code and that every correct fix passes.

For the experiment, get a free key at https://aistudio.google.com/apikey and set it in the terminal as `GEMINI_API_KEY`. Never save it in a file here.

```
python -m tokenguard run --set new --strategy plain --strategy final --reps 2 --out runs/my-test.jsonl
python -m tokenguard report --out runs/final.jsonl
```

The second command shows the saved results of the final test. Google may use what you send on the free tier to improve its products, so don't point this at private code. Claude models (`--model claude-haiku-5-5`, paid) and local Ollama models also work.

## Files

- `tasks.py`, `tasks_new.py`: the bugs for development and for the final test
- `workspace.py`, `docker_runner.py`: the agent's tools, the scoring and the container
- `strategies.py`, `controller.py` to `controller5.py`: the strategies
- `agent.py`, `models.py`: the agent loop, costs and connections to the AI services
- `runs/final.jsonl`: the final test. `runs/results.jsonl`: the first set. `runs/pilot.jsonl`: early runs with the 10-step limit, not valid for comparison. `runs/local.jsonl`: a small test with a local Ollama model

## Related work

The ideas tested here are not new. Similar ones appear in [SpannerCG](https://cloud.google.com/blog/products/databases/cut-ai-coding-agent-token-costs-with-code-graphs-on-spanner) (code graphs), [XAgent](https://arxiv.org/abs/2609.09769) (using what ran to find the bug), [EET](https://arxiv.org/abs/2601.05777) (stopping early), [observation masking](https://arxiv.org/abs/2508.21433) (forgetting old output) and [CoACT](https://arxiv.org/abs/2607.02911) (why fewer tokens may not cost less).

Built with help from Claude. Jinja is BSD-licensed and is downloaded, not included.
