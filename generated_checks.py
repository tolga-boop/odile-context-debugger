"""Generate small, inspectable counterexamples before asking for a patch.

Supply render(document, source, options) from a trusted isolated runner. Return
a string for output, None for a target exception, and raise on harness errors.
Options are overrides to the example's own settings. Never execute text here.
"""

import ast
import io
import keyword
import re
import tokenize
from dataclasses import dataclass, field
from difflib import SequenceMatcher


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

    def __call__(self, document):
        return {
            case.label(i): self.render(document, case.source, dict(case.options)) == case.expected
            for i, case in enumerate((self.example, *self.probes))
        }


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


def _text_variants(source, expected, observed, run):
    """Keep a substitution only if the original program transports it exactly.

    With a failing renderer or no evidence for an invariant we skip that family.
    No new expected output comes from running the proposed code.
    """
    if observed is None:
        return
    words = dict.fromkeys(re.findall(r"\b[A-Za-z]+\b|\b[0-9]+\b", source))
    eligible = [
        w
        for w in words
        if not keyword.iskeyword(w)
        and not keyword.issoftkeyword(w)
        and source.count(w) == expected.count(w) == observed.count(w) == 1
    ]
    # Test different positions even if the first token is syntax.
    for w in sorted(eligible, key=len, reverse=True)[:5]:
        chars = ("5", "7") if w.isdigit() else ("k", "v")
        for char in chars:
            new = w[:-1] + (char.upper() if w[-1].isupper() else char)
            if (
                keyword.iskeyword(new)
                or keyword.issoftkeyword(new)
                or new in source
                or new in expected
                or new in observed
            ):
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
            for other in ("u", "b", "r", "R"):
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


def generate(document, source, expected, render, *, variants=None):
    """Build a check for debugger_fix.repair. Inspect check.probes for exact test data.

    Only use with deterministic transforms. Treat inferred examples as additional
    evidence, never a proof of correctness beyond those examples. A passing source
    file does not become a repair target through a generated expectation.
    """
    if not isinstance(source, str) or not isinstance(expected, str):
        raise TypeError("source and expected must be strings")
    example = Probe("reported behavior", source, expected)

    def run(s):
        return _observed(render, document, s)

    observed = run(source)
    if run(source) != observed:
        raise ValueError("unstable original example")
    probes = []
    python_mode = variants is python_variants or variants is isort_variants
    if observed != expected and max(len(source), len(expected)) <= 4096:
        seen = {(source, ())}

        def add(items, budget):
            for item in items:
                key = item.source, tuple(sorted(item.options.items()))
                if key in seen:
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
            add(variants(source, expected), 6)
        add(_passing_neighbors(source, expected, run), 2)
        add(_text_variants(source, expected, observed, run), 4)
    return GeneratedCheck(render, example, tuple(probes))
