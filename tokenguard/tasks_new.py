"""Ten bugs for the final test. Written on 2026-12-28, after the `final` strategy's rules
were chosen. They were checked only for being valid tasks, never for how a strategy does.
"""
from .tasks import Task

NEW_TASKS = [
    Task(
        "indent-first", "narrow",
        "`{{ text|indent(2, first=true) }}` doesn't indent the first line. "
        "The spaces turn up at the end of the text instead.",
        "filters.py",
        "        rv = indention + rv\n",
        "        rv = rv + indention\n",
        """from jinja2 import Environment
out = Environment().from_string("{{ 'a\\\\nb'|indent(2, first=true) }}").render()
assert out == "  a\\n  b", repr(out)
""",
    ),
    Task(
        "slice-fill", "narrow",
        "The `slice` filter with a fill value doesn't fill every short column. "
        "`[1, 2, 3, 4]|slice(3, 0)` leaves the second column one item short.",
        "filters.py",
        "slice_number >= slices_with_extra:",
        "slice_number > slices_with_extra:",
        """from jinja2 import Environment
out = Environment().from_string("{{ [1, 2, 3, 4]|slice(3, 0)|list }}").render()
assert out == "[[1, 2], [3, 0], [4, 0]]", out
""",
    ),
    Task(
        "filesize-binary", "narrow",
        "`{{ 1048576|filesizeformat(true) }}` prints 1.0 KiB, but it should be 1.0 MiB. "
        "The unit names are one step too small in the `filesizeformat` filter.",
        "filters.py",
        "unit = base ** (i + 2)",
        "unit = base ** (i + 3)",
        """from jinja2 import Environment
out = Environment().from_string("{{ 1048576|filesizeformat(true) }}").render()
assert out == "1.0 MiB", out
""",
    ),
    Task(
        "loop-cycle", "narrow",
        "`loop.cycle('odd', 'even')` starts with 'even' on the first row. It should start with 'odd'.",
        "runtime.py",
        "return args[self.index0 % len(args)]",
        "return args[self.index % len(args)]",
        """from jinja2 import Environment
out = Environment().from_string("{% for x in 'abc' %}{{ loop.cycle('o', 'e') }}{% endfor %}").render()
assert out == "oeo", out
""",
    ),
    Task(
        "nested-folder", "misleading",
        "DictLoader can't find templates whose names contain a folder. 'admin/users/list.html' "
        "gives TemplateNotFound although 'users/list.html' is in the dict that I mounted under "
        "'admin'. 'admin/home.html' works. The dict lookup in DictLoader must be wrong.",
        "loaders.py",
        "prefix, name = template.split(self.delimiter, 1)",
        "prefix, name = template.rsplit(self.delimiter, 1)",
        """from jinja2 import DictLoader, Environment, PrefixLoader
env = Environment(loader=PrefixLoader({"admin": DictLoader({"home.html": "h", "users/list.html": "u"})}))
assert env.get_template("admin/home.html").render() == "h"
out = env.get_template("admin/users/list.html").render()
assert out == "u", out
""",
    ),
    Task(
        "inline-if", "misleading",
        "The inline if is broken. `{{ 'big' if 3 > 2 else 'small' }}` prints small. "
        "With variables in place of the numbers it prints big. I think the else part is "
        "always chosen when the template is compiled.",
        "nodes.py",
        "result = _cmpop_to_func[op.op](value, new_value)",
        "result = _cmpop_to_func[op.op](new_value, value)",
        """from jinja2 import Environment
out = Environment().from_string("{{ 'big' if 3 > 2 else 'small' }}").render()
assert out == "big", out
""",
    ),
    Task(
        "super-missing", "misleading",
        "Template inheritance doesn't load the parent. {{ super() }} fails with \"there is no "
        "parent block called 'body'\", but base.html does define that block. It looks like "
        "{% extends %} isn't loading base.html.",
        "runtime.py",
        "index = blocks.index(current) + 1",
        "index = blocks.index(current) + 2",
        """from jinja2 import DictLoader, Environment
env = Environment(loader=DictLoader({
    "base.html": "{% block body %}base{% endblock %}",
    "page.html": "{% extends 'base.html' %}{% block body %}{{ super() }}+page{% endblock %}"}))
out = env.get_template("page.html").render()
assert out == "base+page", out
""",
    ),
    Task(
        "unescaped-pages", "open",
        "A security scan found that some of our pages print user input without escaping it. "
        "We use select_autoescape(). The affected pages all came from an old Windows system "
        "and have names like INDEX.HTML.",
        "utils.py",
        "        template_name = template_name.lower()\n",
        "        template_name = template_name.strip()\n",
        """from jinja2 import DictLoader, Environment, select_autoescape
env = Environment(loader=DictLoader({"INDEX.HTML": "{{ x }}"}), autoescape=select_autoescape())
out = env.get_template("INDEX.HTML").render(x="<b>")
assert out == "&lt;b&gt;", out
""",
    ),
    Task(
        "repeated-arguments", "open",
        "We have a macro `row(first)` that prints `first` and then everything in `varargs`. "
        "Calling row('a', 'b', 'c') prints a a b c instead of a b c.",
        "runtime.py",
        "arguments.append(args[self._argument_count :])",
        "arguments.append(args)",
        """from jinja2 import Environment
t = "{% macro row(first) %}{{ first }}{% for v in varargs %} {{ v }}{% endfor %}{% endmacro %}{{ row('a', 'b', 'c') }}"
out = Environment().from_string(t).render()
assert out == "a b c", out
""",
    ),
    Task(
        "joined-lines", "open",
        "After we turned on lstrip_blocks, lines of our generated config file run together. "
        "The line break before an indented {% if %} disappears.",
        "lexer.py",
        'l_pos = text.rfind("\\n") + 1',
        'l_pos = text.rfind("\\n")',
        """from jinja2 import Environment
out = Environment(lstrip_blocks=True).from_string("a\\n    {% if true %}b{% endif %}").render()
assert out == "a\\nb", repr(out)
""",
    ),
]
