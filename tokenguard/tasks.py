"""Ten planted bugs in Jinja 3.1.6.

kind:
  narrow      the report points at the right place
  misleading  the reporter blames the wrong component
  open        the reporter describes a symptom and blames nothing

`old` is the correct code and `new` is the bug. `repro` is a script that
fails while the bug is present and passes once it is fixed.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Task:
    id: str
    kind: str
    report: str
    file: str
    old: str
    new: str
    repro: str


# Enough context to tell the `or` node from the identical-looking `and` node.
OR_NODE = """operator = "or"

    def as_const(self, eval_ctx: t.Optional[EvalContext] = None) -> t.Any:
        eval_ctx = get_eval_context(self, eval_ctx)
        return self.left.as_const(eval_ctx) """

TASKS = [
    Task(
        "truncate-killwords", "narrow",
        "The `truncate` filter returns text longer than the length I asked for "
        "when I pass killwords=True. It should count the '...' ending as part of the length.",
        "filters.py",
        "return s[: length - len(end)] + end",
        "return s[:length] + end",
        """from jinja2 import Environment
out = Environment().from_string("{{ 'abcdefghijklmnop'|truncate(8, true, '...', 0) }}").render()
assert out == "abcde...", out
""",
    ),
    Task(
        "round-floor", "narrow",
        "`{{ 42.55|round(1, 'floor') }}` gives 42.0 instead of 42.5. "
        "The `round` filter seems to lose the decimals for 'floor' and 'ceil'.",
        "filters.py",
        "func(value * (10**precision)) / (10**precision)",
        "func(value * (10**precision)) // (10**precision)",
        """from jinja2 import Environment
out = Environment().from_string("{{ 42.55|round(1, 'floor') }}").render()
assert out == "42.5", out
""",
    ),
    Task(
        "batch-fill", "narrow",
        "The `batch` filter with a fill value leaves the last row one item short.",
        "filters.py",
        "tmp += [fill_with] * (linecount - len(tmp))",
        "tmp += [fill_with] * (linecount - len(tmp) - 1)",
        """from jinja2 import Environment
out = Environment().from_string("{{ [1, 2, 3, 4]|batch(3, 0)|list }}").render()
assert out == "[[1, 2, 3], [4, 0, 0]]", out
""",
    ),
    Task(
        "loop-revindex", "narrow",
        "Inside a for loop, `loop.revindex` ends at 0 on the last item. "
        "It is documented as counting down to 1.",
        "runtime.py",
        'def revindex(self) -> int:\n        """Number of iterations from the end of the loop, ending at 1.\n\n        Requires calculating :attr:`length`.\n        """\n        return self.length - self.index0',
        'def revindex(self) -> int:\n        """Number of iterations from the end of the loop, ending at 1.\n\n        Requires calculating :attr:`length`.\n        """\n        return self.length - self.index',
        """from jinja2 import Environment
out = Environment().from_string("{% for x in 'abc' %}{{ loop.revindex }}{% endfor %}").render()
assert out == "321", out
""",
    ),
    Task(
        "stale-reload", "misleading",
        "My template loader is broken. I edit a template file while the app is running and "
        "keep getting the old text, even though auto_reload is on. I think the loader's check "
        "for whether the source file has changed is wrong.",
        "environment.py",
        "not self.auto_reload or template.is_up_to_date",
        "self.auto_reload or template.is_up_to_date",
        """from jinja2 import Environment, FunctionLoader
src = {"text": "old"}
def load(name):
    text = src["text"]
    return text, None, lambda: src["text"] == text
env = Environment(loader=FunctionLoader(load), auto_reload=True)
assert env.get_template("a").render() == "old"
src["text"] = "new"
out = env.get_template("a").render()
assert out == "new", out
""",
    ),
    Task(
        "slow-hot-template", "misleading",
        "Page rendering has become slow. Our base layout is used on every request, yet the "
        "profiler shows it being loaded and compiled again and again. Reading templates from "
        "disk must be the problem, so please fix the template loader.",
        "utils.py",
        "if self._queue[-1] != key:",
        "if self._queue[-1] == key:",
        """from jinja2 import Environment, FunctionLoader
loads = []
def load(name):
    loads.append(name)
    return name
env = Environment(loader=FunctionLoader(load), cache_size=2)
env.get_template("base")
for page in ("p1", "p2", "p3", "p4"):
    env.get_template("base")
    env.get_template(page)
assert loads.count("base") == 1, f"base was loaded {loads.count('base')} times"
""",
    ),
    Task(
        "title-literal", "misleading",
        "The `title` filter is broken. `{{ ('' or 'guest')|title }}` prints nothing, but it "
        "should print Guest. Strangely it works if I use a variable instead of the literal ''.",
        "nodes.py",
        OR_NODE + "or self.right.as_const(eval_ctx)",
        OR_NODE + "and self.right.as_const(eval_ctx)",
        """from jinja2 import Environment
out = Environment().from_string("{{ ('' or 'guest')|title }}").render()
assert out == "Guest", repr(out)
""",
    ),
    Task(
        "lost-variable", "misleading",
        "render() is dropping variables that I pass in. I call render(heading='Home') and "
        "{{ heading }} comes out empty. It only happens in templates that also have "
        "{% if special %}{% set heading = 'Special' %}{% endif %} above it, with special false. "
        "I think the context's variable lookup is wrong.",
        "idtracking.py",
        "self.loads[target] = (VAR_LOAD_RESOLVE, name)",
        "self.loads[target] = (VAR_LOAD_UNDEFINED, None)",
        """from jinja2 import Environment
t = "{% if special %}{% set heading = 'Special' %}{% endif %}{{ heading }}"
out = Environment().from_string(t).render(heading="Home", special=False)
assert out == "Home", repr(out)
""",
    ),
    Task(
        "missing-text", "open",
        "Part of our output disappears. With autoescape on, {{ first ~ ' ' ~ link }} prints "
        "only the link when link is safe HTML. The first name is missing. Two plain strings "
        "work fine.",
        "runtime.py",
        'return Markup("").join(chain(buf, iterator))',
        'return Markup("").join(chain(buf[-1:], iterator))',
        """from jinja2 import Environment
from markupsafe import Markup
env = Environment(autoescape=True)
out = env.from_string("{{ first ~ ' ' ~ link }}").render(first="Ana", link=Markup("<a>x</a>"))
assert out == "Ana <a>x</a>", out
""",
    ),
    Task(
        "old-page-after-restart", "open",
        "After we deploy changed templates and restart the server, some pages still show the "
        "previous version. Deleting the temp folder fixes it until the next deploy.",
        "bccache.py",
        "checksum = self.get_source_checksum(source)",
        "checksum = self.get_source_checksum(name)",
        """import tempfile
from jinja2 import DictLoader, Environment, FileSystemBytecodeCache
with tempfile.TemporaryDirectory() as d:
    def page(text):
        env = Environment(loader=DictLoader({"a": text}), bytecode_cache=FileSystemBytecodeCache(d))
        return env.get_template("a").render()
    assert page("old") == "old"
    out = page("new")
    assert out == "new", out
""",
    ),
]
