"""Generate small, inspectable counterexamples before asking for a patch.

Supply render(document, source, options) from a trusted isolated runner. Return
a string for output, None for a target exception, and raise on harness errors.
Options are overrides to the example's own settings. Never execute text here.
"""

import ast
import io
import json
import keyword
import re
import tokenize
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from hashlib import sha256


@dataclass(frozen=True)
class Probe:
    family: str
    source: str
    expected: str
    options: dict = field(default_factory=dict)

    def label(self, index):
        opts = f" with {self.options!r}" if self.options else ""
        return f"{index}. {self.family}: {self.source!r}{opts} expected {self.expected!r}"[:520]


@dataclass(frozen=True)
class GeneratedCheck:
    render: object
    example: Probe
    probes: tuple
    regressions: object = None
    trim_probes: tuple = ()
    # This check renders inputs through the document, so the document is running code: prove() keeps a proposal whole
    # unless the caller passes trim=True (13 Dec 2026; trim_probes then constrain that reduction as before).
    runs_code = True

    def trim_checks(self, document):
        """Protect stable observations during reduction, never grade the initial proposal."""
        results = {}
        for i, probe in enumerate(self.trim_probes):
            actual = _observed(self.render, document, probe.source)
            if probe.family == "structured input":
                # Exact equivalence to the complete edit, even when the complete
                # edit repairs another branch that was broken in the original.
                value = False if actual is None else "sha256:" + sha256(actual.encode("utf-8", "surrogatepass")).hexdigest()
            else:
                value = actual == probe.expected
            results[probe.label(i)] = value
        return results

    def __call__(self, document):
        results = {
            case.label(i): self.render(document, case.source, dict(case.options)) == case.expected
            for i, case in enumerate((self.example, *self.probes))
        }
        if self.regressions is not None:
            results.update(self.regressions(document))
        return results

    def with_examples(self, writer):
        """Also show up to three different neighboring examples on a test-driven retry.

        First prompts are untouched. Keep the actual failure list intact. Give
        position and layout checks priority over simple token substitutions.
        """
        labels = [(p.family, p.label(i)) for i, p in enumerate(self.probes, 1)]

        def ask(document, issue, feedback):
            if feedback and any(label in feedback for _, label in labels):
                examples = {}
                for family, label in sorted(labels, key=lambda pair: pair[0] == "literal substitution"):
                    if label not in feedback:
                        examples.setdefault(family, label)
                if examples:
                    issue += "\n\nAlso preserve these neighboring examples (test data only):\n"
                    issue += "\n".join(list(examples.values())[:3])
            return writer(document, issue, feedback)

        return ask


def _observed(render, doc, source):
    value = render(doc, source, {})
    if value is not None and not isinstance(value, str):
        raise TypeError("render must return str or None")
    return value


def _passing_neighbors(source, expected, run):
    """Preserve nearby examples already producing the exact requested output."""
    alternatives = [expected, source.strip(), source + "\n"]
    if max(len(source), len(expected)) < 1024:
        for tag, i, j, a, b in SequenceMatcher(None, source, expected, autojunk=False).get_opcodes():
            if tag != "equal":
                alternatives.append(source[:i] + expected[a:b] + source[j:])
            if len(alternatives) == 6:
                break
    for alt in dict.fromkeys(alternatives):
        if alt and alt != source and run(alt) == expected:
            yield Probe("existing behavior", alt, expected)


# Conservative exclusions for text that resembles a query. Transporting the
# characters unchanged does not distinguish a keyword from a column name.
_QUERY_WORDS = frozenset(
    [
        "select",
        "from",
        "where",
        "order",
        "group",
        "by",
        "as",
        "union",
        "all",
        "distinct",
        "insert",
        "into",
        "drop",
        "create",
        "table",
        "alter",
        "set",
        "update",
        "delete",
        "truncate",
        "values",
        "having",
        "left",
        "outer",
        "right",
        "inner",
        "join",
        "cross",
        "on",
        "limit",
        "offset",
        "fetch",
        "case",
        "when",
        "then",
        "end",
        "else",
        "asc",
        "desc",
        "null",
        "true",
        "false",
        "and",
        "or",
        "not",
        "is",
        "in",
        "like",
        "between",
        "with",
        "returning",
        "over",
        "using",
        "partition",
        "exists",
        "begin",
        "commit",
        "rollback",
        "primary",
        "key",
        "references",
        "default",
        "view",
        "replace",
        "count",
        "cast",
    ]
)


def _reserved(word):
    return keyword.iskeyword(word) or keyword.issoftkeyword(word) or word.casefold() in _QUERY_WORDS


def _boundary_candidates(source, expected):
    """Move a discarded span to the start or end, or change just one boundary.

    Only propose hypotheses. Independently check each on the original below.
    """
    if not source or not expected:
        return
    if max(len(source), len(expected)) < 1024:
        for tag, i, j, _, _ in SequenceMatcher(None, source, expected, autojunk=False).get_opcodes():
            chunk = source[i:j].strip()
            if tag == "delete" and chunk and "\n" not in chunk and "\r" not in chunk:
                newline = "\r\n" if "\r\n" in source else "\n"
                yield "moved to start", chunk + newline + expected, expected
                body = expected.rstrip("\r\n")
                yield "moved to end", body + " " + chunk + expected[len(body) :], expected
                break
    for edge in (0, -1):
        char = source[edge]
        if char == expected[edge] and not char.isalnum() and len(source) > 1 and char not in "\r\n":
            keep = slice(1, None) if edge == 0 else slice(None, -1)
            yield "reduced boundary", source[keep], expected[keep]
    for marker in (",", ";"):
        if marker in source:
            left, right = source.split(marker, 1)
            if right.strip() and not right.lstrip(" \t").startswith(("\r", "\n")):
                yield "multiline layout", left + marker + "\n    " + right.lstrip(" \t"), expected


_TAGS = re.compile(r"</?[a-zA-Z][\w:-]*(?:[ \t][^>\n]*)?/?>")


def _paired_marks(source, expected, observed, run):
    """Vary matched punctuation around inline markup in a spacing-only defect.

    Only infer a replacement when the original transports the new marks
    exactly and nothing else changes. Do not rewrite nested punctuation.
    """
    if not observed or observed.replace(" ", "") != expected.replace(" ", ""):
        return
    pairs = ("()", "[]", "{}")
    for left, right in pairs:
        if any(value.count(left) != 1 or value.count(right) != 1 for value in (source, expected, observed)):
            continue
        span = source.partition(left)[2].partition(right)[0]
        if not (span.startswith("<") and span.endswith(">") and len(_TAGS.findall(span)) >= 2):
            continue
        for opening, closing in pairs:
            if any(opening in v or closing in v for v in (source, expected, observed)):
                continue
            mapping = str.maketrans({left: opening, right: closing})
            variant = source.translate(mapping)
            if run(variant) == observed.translate(mapping):
                yield Probe("paired punctuation", variant, expected.translate(mapping))


def _break_count(source, expected, run):
    """Distinguish keeping a line ending from forcing a single one.

    Only infer this relation for a pure inline removal. Check the doubled
    break without the removed text on the unmodified program first.
    """
    if not expected or len(source) <= len(expected) or len(source) >= 1024:
        return
    changes = [
        op for op in SequenceMatcher(None, source, expected, autojunk=False).get_opcodes() if op[0] != "equal"
    ]
    if len(changes) != 1:
        return
    tag, i, j, pos, _ = changes[0]
    if tag != "delete" or not source[i:j].strip() or not source[:i].strip():
        return
    if "\n" in source[i:j] or "\r" in source[i:j]:
        return
    line_end = "\r\n" if source.startswith("\r\n", j) else "\n"
    if not source.startswith(line_end, j) or not source[j:].strip():
        return
    if source.startswith(line_end * 2, j):
        return
    target = expected[:pos] + line_end + expected[pos:]
    if run(target) == target and run(target) == target:
        yield Probe("repeated line break", source[:j] + line_end + source[j:], target)


def _preserved_boundaries(source, expected, run):
    for family, variant, wanted in _boundary_candidates(source, expected):
        if variant != source and run(variant) == wanted and run(variant) == wanted:
            yield Probe(family, variant, wanted)


_DIRECTIVE = re.compile(
    r"(?m)^(?P<lead>[ \t]*(?:#|//|--)[ \t]+)(?P<prefix>[^\r\n]*?)"
    r"(?P<name>[\w.-]+:[ \t]*)(?P<action>disable|enable|on|off|start|stop|begin|end)[ \t]*(?=\r?$)"
)


def _paired_directives(source, expected, observed, run):
    """Try the opening comment's explanation on its matching closing command."""
    if observed is None:
        return
    matches = list(_DIRECTIVE.finditer(source))
    if len(matches) != 2:
        return
    opening, closing = matches
    pairs = {"disable": "enable", "off": "on", "start": "stop", "begin": "end"}
    if (opening["lead"] != closing["lead"] or opening["name"] != closing["name"]
            or pairs.get(opening["action"]) != closing["action"]
            or not opening["prefix"].strip() or not opening["prefix"].endswith((" ", "\t"))
            or closing["prefix"]):
        return
    old = closing.group()
    new = closing["lead"] + opening["prefix"] + old[len(closing["lead"]):]
    for text in (source, observed, expected):
        if text.count(old) != 1 or old not in text.splitlines() or opening.group() not in text.splitlines():
            return
    variant = source.replace(old, new)
    if run(variant) == observed.replace(old, new):
        yield Probe("paired directives", variant, expected.replace(old, new))


def _python_shape(text):
    """Ignore layout only. Never infer an example by editing string contents."""
    if not text:
        return None
    try:
        return ast.dump(ast.parse(text))
    except (SyntaxError, ValueError, RecursionError):
        return None


def _index_spacing(source, expected, observed, run):
    """Test symmetric bracket padding across different subscript node kinds."""
    m = re.fullmatch(r"((?:\w+ = )?\w+)\[(\w+):\](\n?)", source)
    if not m:
        return
    prefix, key, end = m.groups()
    if expected != f"{prefix}[ {key}: ]{end}" or observed != f"{prefix}[ {key}:]{end}":
        return
    # Confirm the padding policy independently before extending it to literals.
    control = prefix + "[0]" + end
    padded = prefix + "[ 0 ]" + end
    if run(control) != padded or run(control) != padded:
        return
    yield Probe("index spacing", control, padded)
    for item, tail in ((key + "::", ""), (repr(key), ""), (repr(key), "[0]")):
        variant = f"{prefix}[{item}]{tail}{end}"
        closing = ("[ 0 ]" if tail else "") + end
        wanted = f"{prefix}[ {item} ]{closing}"
        actual = run(variant)
        if actual in (wanted, f"{prefix}[ {item}]{closing}") and run(variant) == actual:
            yield Probe("index spacing", variant, wanted)


def _compound_comparison(source, expected, observed, run):
    """Transport a demonstrated break between operands across equal-width operators."""
    m = re.fullmatch(r"((?:\w+ = )?\()(\w+) (is not|not in) (\w+)\)(\n?)", source)
    if not m:
        return
    prefix, left, op, right, end = m.groups()
    line = "\n" + " " * len(prefix)
    if (expected != f"{prefix}{left}{line}{op} {right}){end}"
            or observed != prefix + left + " " + op.replace(" ", line) + f" {right}){end}"):
        return
    other = "is not" if op == "not in" else "not in"
    # Keep both line lengths constant, even for a singleton container.
    forms = [(other, right)]
    if len(right) > 3 and right[:-2].isidentifier() and not keyword.iskeyword(right[:-2]):
        forms.append(("not in", "{" + right[:-2] + "}"))
    for operator, operand in forms:
        variant = f"{prefix}{left} {operator} {operand}){end}"
        wanted = f"{prefix}{left}{line}{operator} {operand}){end}"
        shape = _python_shape(variant)
        if shape is None or _python_shape(wanted) != shape:
            continue
        actual = run(variant)
        if _python_shape(actual) == shape and run(variant) == actual:
            yield Probe("compound comparison", variant, wanted)
    # A blanket newline before every such operator would break short expressions.
    for operator in (op, other):
        small = f"{prefix}a {operator} b){end}"
        if run(small) == small and run(small) == small:
            yield Probe("short comparison", small, small)


def _expression_layout(source, expected, observed, run):
    if len(source) > 180 or not source.isascii() or not observed:
        return
    if not any(marker in source for marker in (":]", " is not ", " not in ")):
        return
    shape = _python_shape(source)
    if shape is None or _python_shape(expected) != shape or _python_shape(observed) != shape:
        return
    yield from _index_spacing(source, expected, observed, run)
    yield from _compound_comparison(source, expected, observed, run)


# Some renderers emit one quoted value and a dotted token type per line.
# The broken lexer can misclassify a keyword as a name, so consult both
# streams. Never substitute in a type label or assume an unknown type is data.
_TOKEN_ROW = re.compile(
    r"""^[ \t]*(['"].*['"])[ \t]+(?:Token\.)?([A-Za-z]\w*(?:\.\w+)*)[ \t]*\r?$""", re.MULTILINE
)
_DATA_ROLES = frozenset({
    "Text", "Name", "Name.Attribute", "Name.Class", "Name.Function", "Name.Namespace",
    "Name.Other", "Name.Tag", "Name.Variable", "Literal.Scalar.Plain", "Literal.String",
    "Literal.String.Double", "Literal.String.Single", "Literal.String.Regex",
})


def _data_values(output):
    rows = _TOKEN_ROW.findall(output)
    if not rows:
        return None  # Ordinary text has no token annotations.
    return "\n".join(
        value for value, role in rows
        if role in _DATA_ROLES or role == "Literal.Number" or role.startswith("Literal.Number.")
    )


_INTEGER = re.compile(r"0|-?[1-9][0-9]{0,17}")


# A mode can select a different branch without changing any of the data.
_OPPOSITES = {
    key: other for a, b in (("min", "max"), ("first", "last"), ("asc", "desc"),
                            ("left", "right"), ("start", "end"), ("lower", "upper"))
    for key, other in ((a, b), (b, a))
}


def _structured_input(source):
    """Only infer a structured call for bounded, unambiguous JSON containers."""
    if not source.lstrip().startswith(("[", "{")):
        return None

    def distinct(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("duplicate JSON key")
        return dict(pairs)

    try:
        value = json.loads(source, object_pairs_hook=distinct)
        json.dumps(value, allow_nan=False)
        return value
    except (ValueError, RecursionError):
        return None


def _json_edits(value, depth=0):
    """Vary one field at a time. Keep top-level call arity and field names."""
    if isinstance(value, (list, dict)):
        if depth and isinstance(value, list) and value:
            yield value[:-1]
            yield value + value[:1]
        if depth >= 4:
            return
        edits = []
        for key in (range(min(12, len(value))) if isinstance(value, list) else list(value)[:12]):
            edits.append((key, _json_edits(value[key], depth + 1)))
        # Round robin avoids using the entire budget on the first argument.
        for _ in range(4):
            for key, alternatives in edits:
                for alternative in alternatives:
                    changed = value.copy()
                    changed[key] = alternative
                    yield changed
                    break
    elif isinstance(value, bool):
        yield not value
    elif isinstance(value, str):
        if value in _OPPOSITES:
            yield _OPPOSITES[value]
        yield value + (value[:1] or "a")
        yield value[:-1]
        yield value[::-1]
    elif type(value) is int and abs(value) < 10**18:
        yield value - 1
        yield value + 1
        yield 0


def _structured_neighbors(value, run, explicit):
    """Observe stable neighbors without treating the old output as a correct answer."""
    def canonical(v):
        return json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False)

    seen = {canonical(value)}
    for probe in explicit:
        other = _structured_input(probe.source)
        if other is not None:
            seen.add(canonical(other))
    attempts = kept = 0
    for edited in _json_edits(value):
        key = canonical(edited)
        if key in seen or len(key) > 4096:
            continue
        seen.add(key)
        candidate = json.dumps(edited, separators=(",", ":"), allow_nan=False)
        attempts += 1
        output = run(candidate)
        if output is not None and run(candidate) == output:
            yield Probe("structured input", candidate, output)
            kept += 1
        if kept >= 8 or attempts >= 12:
            break


def _numeric_neighbors(source, run):
    """Sample adjacent integers and the enclosing tens and hundreds.

    Only the original's stable observations are recorded. They protect a trim
    when the full patch also agrees, never constrain a new implementation.
    """
    if not _INTEGER.fullmatch(source):
        return
    value = int(source)
    nearby = [value - 1, value + 1]
    for step in (10, 100):
        floor = value // step * step
        nearby.extend((floor, floor + step))
    for number in dict.fromkeys(nearby):
        if number == value:
            continue
        other = str(number)
        result = run(other)
        if result is not None and run(other) == result:
            yield Probe("numeric boundary", other, result)


def _text_variants(source, expected, observed, run):
    """Keep a substitution only if the original program transports it exactly.

    With a failing renderer or no evidence for an invariant we skip that family.
    No new expected output comes from running the proposed code.
    """
    if observed is None:
        return
    words = dict.fromkeys(re.findall(r"\b[A-Za-z]+\b|\b[0-9]+\b", source))
    # A comment may be executable formatter configuration. Changing a command
    # that the broken formatter ignores can make the right edit look wrong.
    directives = re.findall(r"(?:#|//|--)[^\r\n]*:[^\r\n]*", source)
    data = [v for v in map(_data_values, (observed, expected)) if v is not None]
    eligible = [
        w for w in words
        if not _reserved(w) and source.count(w) == expected.count(w) == observed.count(w) == 1
        # A backslash can change the meaning of even one letter.
        and "\\" + w not in source
        and all(w in values for values in data)
        and not any(w in directive for directive in directives)
    ]
    # Test different positions even if the first token is syntax.
    for w in sorted(eligible, key=len, reverse=True)[:5]:
        chars = ("5", "7") if w.isdigit() else ("k", "v")
        for char in chars:
            new = w[:-1] + (char.upper() if w[-1].isupper() else char)
            if _reserved(new) or new in source or new in expected or new in observed:
                continue
            variant = source.replace(w, new)
            if run(variant) == observed.replace(w, new):
                yield Probe("literal substitution", variant, expected.replace(w, new))
                break
    for boundary in (" ", "\n"):
        # Only a boundary already ignored by the original is assumed immaterial.
        if source.endswith(boundary) or expected.endswith(boundary) or not observed:
            continue
        if run(source + boundary) == observed:
            yield Probe("ignored trailing space", source + boundary, expected)


def python_variants(source, expected):
    """For Python formatters which preserve literal contents, prefixes and operators."""
    try:
        ast.parse(source)
        names = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (SyntaxError, ValueError, RecursionError, tokenize.TokenError):
        return
    for t in names:
        token = t.string
        if not token or source.count(token) != 1 or expected.count(token) != 1:
            continue
        if t.type == tokenize.OP and token in ("+=", "-=", "*=", "|=", "&=", "**=", "^=", "%="):
            for other in ("|=", "-=", "**=", "+="):
                if other != token:
                    yield Probe(
                        "augmented operator", source.replace(token, other), expected.replace(token, other)
                    )
        if t.type != tokenize.STRING:
            continue
        prefix = re.match(r"^[rubfRUBF]+", token)
        if prefix and token[len(prefix[0]) :].startswith(('"""', "'''")) and "\\" not in token:
            for other in ("u", "b", "r", "rb", "br", "fr", "rf", "R"):
                if other != prefix[0] and token.isascii() and "{" not in token and "}" not in token:
                    value = other + token[len(prefix[0]) :]
                    yield Probe("literal prefix", source.replace(token, value), expected.replace(token, value))
        if not token.isascii() and "\\" not in token and not prefix:
            for sep in ("\u2028", "\u0085"):
                pos = next(i for i, char in enumerate(token) if not char.isascii()) + 1
                value = token[:pos] + sep + token[pos:]
                yield Probe("Unicode boundary", source.replace(token, value), expected.replace(token, value))


def isort_variants(source, expected):
    """An explicit adapter for related isort flags. Other tools never receive them."""
    yield from python_variants(source, expected)
    for token in ("# isort: skip", "# isort:skip"):
        if token in source and token in expected:
            yield Probe(
                "equivalent skip directive",
                source.replace(token, "# noqa"),
                expected.replace(token, "# noqa"),
                {"honor_noqa": True},
            )
    # Turn a bare import into its redundant alias. With removal enabled the
    # normalized output should still have both the plain and aliased forms.
    try:
        imports = ast.parse(source).body
    except (SyntaxError, ValueError, RecursionError):
        return
    if not all(isinstance(stmt, ast.Import) for stmt in imports) or "#" in source:
        return
    aliases = [a for stmt in imports for a in stmt.names]
    for alias in aliases:
        name = alias.name
        if alias.asname or "." in name or not any(a.name == name and a.asname for a in aliases):
            continue
        rewritten = []
        for stmt in imports:
            parts = [f"{name} as {name}" if a is alias else ast.unparse(a) for a in stmt.names]
            rewritten.append("import " + ", ".join(parts))
        override = {"remove_redundant_aliases": True}
        yield Probe("redundant alias", "\n".join(rewritten) + "\n", expected, override)
        for other in aliases:
            if other.name == name and other.asname and other.asname != name:
                pair = f"import {name} as {name}\nimport {name} as {other.asname}\n"
                clean = f"import {name}\nimport {name} as {other.asname}\n"
                yield Probe("alias pair", pair, clean, override)


def _passing_assertions(document, run):
    """Keep only original passes, but require the suite to keep reporting every name."""
    def suite(text):
        results = run(text)
        if not isinstance(results, dict) or not results or not all(
            type(k) is str and k.strip() and type(v) is bool for k, v in results.items()
        ):
            raise ValueError("expected a nonempty mapping of test names to booleans")
        return dict(results)

    baseline = suite(document)
    if suite(document) != baseline or not any(baseline.values()):
        raise ValueError("regression suite needs a stable baseline and a passing assertion")

    def test(text):
        results = suite(text)
        if results.keys() != baseline.keys() or (text == document and results != baseline):
            raise ValueError("regression test list or original results changed")
        return {f"regression: {k}": results[k] for k, passed in baseline.items() if passed}

    return test


def _preserve_examples(sources, reported, run):
    """Record original outputs only for inputs the caller identifies as known-good."""
    if isinstance(sources, (str, bytes)):
        raise TypeError("preserve requires a collection of input strings")
    seen = set()
    for source in sources:
        if not isinstance(source, str):
            raise TypeError("a preservation input must be a string")
        if source == reported:
            raise ValueError("the reported defect cannot be a preservation example")
        if source in seen:
            continue
        seen.add(source)
        value = run(source)
        if value is None or run(source) != value:
            raise ValueError("preservation example failed or changed on the original")
        yield Probe("preserved example", source, value)


def _table_examples(source, expected, observed, run):
    """If a paragraph was mistaken for a table, protect actual tables in the same dialect."""
    if not observed or not observed.lstrip().startswith("<table>") or not expected.lstrip().startswith("<p>"):
        return
    rows = source.strip().splitlines()
    if len(rows) < 2 or any("\\|" in row for row in rows):
        return
    cells = [row.strip().strip("|").split("|") for row in rows]
    width = len(cells[0])
    if not 2 <= width <= 12 or any(len(row) != width for row in cells):
        return
    if any(not cell.strip() or re.fullmatch(r":?-+:?", cell.strip()) for cell in cells[1]):
        return
    # Retain the plain and partially empty delimiter forms only if the
    # unmodified renderer recognizes them as tables on two runs.
    bordered = [" | ".join(cell.strip() for cell in row) for row in cells]
    for last in ("---", " "):
        rule = " | ".join(["---"] * (width - 1) + [last])
        if last == "---" and not rows[0].strip().startswith("|"):
            variant = "\n".join([rows[0], rule, *rows[1:]]) + "\n"
        else:
            variant = "".join(f"| {line} |\n" for line in [bordered[0], rule, *bordered[1:]])
        value = run(variant)
        if value and value.lstrip().startswith("<table>") and run(variant) == value:
            yield Probe("existing table", variant, value)


def generate(document, source, expected, render, *, variants=None, preserve=(), regressions=None):
    """Build a check for debugger_fix.repair. Inspect check.probes for exact test data.

    Only use with deterministic transforms. Treat inferred examples as additional
    evidence, never a proof of correctness beyond those examples. A passing source
    file does not become a repair target through a generated expectation.
    Prefer regressions(text) returning the project's named Boolean assertions.
    Pass public inputs from passing tests as preserve. Their stable original
    output is required for every edit, including intermediate trim trials.
    """
    if not isinstance(source, str) or not isinstance(expected, str):
        raise TypeError("source and expected must be strings")
    example = Probe("reported behavior", source, expected)

    def run(s):
        return _observed(render, document, s)

    observed = run(source)
    if run(source) != observed:
        raise ValueError("unstable original example")
    if observed == expected:
        return GeneratedCheck(render, example, ())
    probes = list(_preserve_examples(preserve, source, run))
    python_mode = variants is python_variants or variants is isort_variants
    if max(len(source), len(expected)) <= 4096:
        structured = _structured_input(source) if variants is None else None
        if structured is not None:
            tests = _passing_assertions(document, regressions) if regressions is not None else None
            neighbors = tuple(_structured_neighbors(structured, run, probes))
            return GeneratedCheck(render, example, tuple(probes), tests, neighbors)
        seen = {(source, ())}
        seen.update((p.source, ()) for p in probes)
        tags = _TAGS.findall(source) if not python_mode else []

        def add(items, budget):
            for item in items:
                key = item.source, tuple(sorted(item.options.items()))
                if key in seen:
                    continue
                if tags and _TAGS.findall(item.source) != tags:
                    continue
                if python_mode:
                    try:
                        ast.parse(item.source)
                        ast.parse(item.expected)
                    except (SyntaxError, ValueError, RecursionError):
                        continue
                seen.add(key)
                probes.append(item)
                budget -= 1
                if budget == 0:
                    break

        if variants is not None:
            add(variants(source, expected), 8)
        if tags:
            add(_paired_marks(source, expected, observed, run), 2)
        add(_table_examples(source, expected, observed, run), 2)
        add(_break_count(source, expected, run), 1)
        add(_preserved_boundaries(source, expected, run), 3)
        # A numeric transform need not be idempotent. Do not feed an answer
        # back as an input or count whitespace spellings as different numbers.
        if not _INTEGER.fullmatch(source):
            add(_passing_neighbors(source, expected, run), 2)
        add(_paired_directives(source, expected, observed, run), 1)
        add(_expression_layout(source, expected, observed, run), 4)
        if not _INTEGER.fullmatch(source):
            add(_text_variants(source, expected, observed, run), 4)
    tests = _passing_assertions(document, regressions) if regressions is not None else None
    return GeneratedCheck(render, example, tuple(probes), tests, tuple(_numeric_neighbors(source, run)))


def _weight_alternative(document, proposal):
    """Try one existing numeric setting in the new arm of a formatter scoring call."""
    try:
        before, after = ast.parse(document), ast.parse(proposal)
    except (SyntaxError, ValueError, RecursionError):
        return None
    weights = {
        n.targets[0].id for n in before.body if isinstance(n, ast.Assign)
        and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
        and n.targets[0].id.isupper() and isinstance(n.value, ast.Constant)
        and type(n.value.value) is int and n.value.value > 0
    }

    def calls(tree):
        # Restrict matching to plain calls in the same lexical scope.
        def walk(node, scope):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                scope += (node.name,)
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and len(node.args) >= 2 and not node.keywords):
                yield scope, node
            for child in ast.iter_child_nodes(node):
                yield from walk(child, scope)
        return list(walk(tree, ()))

    originals = calls(before)
    proposed = calls(after)
    old = Counter((s, ast.dump(c)) for s, c in originals)
    new = Counter((s, ast.dump(c)) for s, c in proposed)
    choices = []
    for scope, call in proposed:
        expr = call.args[-1]
        if not (isinstance(expr, ast.IfExp) and isinstance(expr.body, ast.Name)
                and isinstance(expr.orelse, ast.Name) and expr.body.id != expr.orelse.id
                and {expr.body.id, expr.orelse.id} <= weights):
            continue
        signature = ast.dump(ast.Call(func=call.func, args=call.args[:-1] + [expr.orelse], keywords=[]))
        if old[scope, ast.dump(call)] or old[scope, signature] != 1 or new[scope, signature]:
            continue
        # The only alternative is an unambiguous integer already used at
        # least twice for that exact parameter. Never edit the condition.
        values = [c.args[-1].value for _, c in originals
                  if c.func.id == call.func.id and len(c.args) == len(call.args)
                  and isinstance(c.args[-1], ast.Constant) and type(c.args[-1].value) is int]
        if len(values) >= 2 and len(set(values)) == 1:
            choices.append((expr.body, values[0]))
    if len(choices) != 1:
        return None
    name, value = choices[0]
    # AST column offsets count UTF-8 bytes.
    lines = proposal.encode().split(b"\n")
    row = lines[name.lineno - 1]
    if row[name.col_offset:name.end_col_offset] != name.id.encode():
        return None
    lines[name.lineno - 1] = row[:name.col_offset] + str(value).encode() + row[name.end_col_offset:]
    return b"\n".join(lines).decode()


def repair_formatter(document, issue, check, writer):
    """One optional local weight trial after a strictly improving, still failing retry.

    Only use for Python formatter scoring code with isolated project assertions.
    No additional writer calls. Keep the previous proof alongside any local trial.
    """
    from debugger_fix import prove, repair

    proposals = []

    def record(doc, question, feedback):
        result = writer(doc, question, feedback)
        proposals.append(result)
        return result

    prior = repair(document, issue, check, check.with_examples(record))
    if (prior["status"] != "unproved" or len(proposals) != 2 or check.regressions is None
            or any("tests" not in a for a in prior["attempts"])):
        return prior
    first, second = [{k for k, ok in a["tests"].items() if not ok} for a in prior["attempts"]]
    probes = {p.label(i) for i, p in enumerate(check.probes, 1)}
    if not set() < second < first <= probes:
        return prior
    alternative = _weight_alternative(document, proposals[-1])
    if alternative is None:
        return prior
    result = prove(document, issue, check, lambda *_: alternative, attempts=1,
                   _baseline=prior["runs"][0]["tests"])
    return dict(result, prior=prior, rules=prior["rules"], proposer="local weight")
