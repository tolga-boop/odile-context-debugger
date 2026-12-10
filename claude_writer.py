"""A writer for debugger_fix.prove(): headless Claude Code on the user's own login (8 Dec 2026).

Tools, MCP servers and settings are off and it runs in an empty temporary folder, so the model sees only the
document, the complaint and, on a retry, the names of failing tests or prove()'s own reason for refusing an edit that
passed. It answers with exact edits; each edit's old text must occur exactly once in that document and no two may
overlap, so the rest of the document stays byte for byte. Not imported by debugger_fix: the core stays offline.

The model is invited to give its best guess when the page does not hold the answer (10 Dec 2026). Under prove() a
wrong guess costs one failed check and an abstention costs the fix: told to answer [] in that case, it made no edit on
8 of 14 broken links we had measured, and invited to guess, 13 of its 14 first answers passed the team's test. The
same prompt without a check also "fixes" pages that are not broken (14 of 14 there): use this writer only under a check.
"""

import json
import re
import subprocess
import tempfile

PROMPT = """You fix documentation bugs. Below are one Markdown document and one user's complaint about it.
Reply with only a JSON array of edits that fix the complaint, each {{"old": "...", "new": "..."}}. Copy each old text
exactly from the document, long enough to occur exactly once. Use the fewest and smallest edits; change nothing else.
Reply [] only if no change is warranted. If the right fix needs information that is not in the document, give your best guess.
{feedback}
Complaint: {issue}

Document:
{document}"""


def _valid(edits):
    return isinstance(edits, list) and all(
        isinstance(e, dict) and set(e) == {"old", "new"} and all(isinstance(v, str) for v in e.values()) and e["old"]
        for e in edits
    )


def _edits(reply):
    """The edit list from a reply, wherever it sits: the whole reply, a fenced block, or the outermost [...] span.
    8 Dec 2026: a correct fix was lost because one sentence came before its JSON block."""
    text = reply.strip()
    spans = [text] + [m[1] for m in re.finditer(r"```[\w-]*\s*(.*?)\s*```", text, re.S)]
    if (a := text.find("[")) != -1 and (b := text.rfind("]")) > a:
        spans.append(text[a : b + 1])
    for span in spans:
        try:
            edits = json.loads(span)
        except ValueError:
            continue
        if _valid(edits):
            return edits
    return None


def claude_writer(model=None, timeout=600, run=subprocess.run):
    """Return write(document, issue, feedback) for prove(). It returns the edited document, or None."""

    def write(document, issue, feedback):
        tests = [f for f in feedback or () if not getattr(f, "is_note", False)]
        refusals = [f for f in feedback or () if getattr(f, "is_note", False)]  # prove()'s own reason, not a test name
        note = ("An earlier proposal still failed these tests: " + ", ".join(tests) + ". Propose a different fix.\n") if tests else ""
        if refusals:
            note += "An earlier proposal passed the tests but was not accepted: " + "; ".join(refusals) + ". Propose a different fix.\n"
        cmd = ["claude", "-p", "--tools", "", "--strict-mcp-config", "--setting-sources", "",
               "--no-session-persistence", "--output-format", "json"]
        if model:
            cmd += ["--model", model]
        with tempfile.TemporaryDirectory() as folder:
            done = run(cmd, input=PROMPT.format(feedback=note, issue=issue, document=document),
                       capture_output=True, text=True, cwd=folder, timeout=timeout)
        if done.returncode:
            raise RuntimeError(f"claude exited {done.returncode}: {done.stderr[-300:]}")
        answer = json.loads(done.stdout)
        if answer.get("is_error"):
            raise RuntimeError(str(answer.get("result"))[:300])
        edits = _edits(str(answer.get("result", "")))
        if not edits:
            return None
        # Every old text is found in the document the writer was shown, exactly once, and no two may overlap
        # (9 Dec 2026 review: edits were applied one after another, so a later one could match text an earlier one
        # had just written).
        spans = []
        for e in edits:
            start = document.find(e["old"])
            if start == -1 or document.find(e["old"], start + 1) != -1:  # also an occurrence that overlaps the first
                return None
            spans.append((start, start + len(e["old"]), e["new"]))
        spans.sort()
        if any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
            return None
        out, at = [], 0
        for start, end, new in spans:
            out += [document[at:start], new]
            at = end
        out = "".join(out + [document[at:]])
        return out if out != document else None

    return write
