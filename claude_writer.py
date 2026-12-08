"""A writer for debugger_fix.prove(): headless Claude Code on the user's own login (8 Dec 2026).

Tools, MCP servers and settings are off and it runs in an empty temporary folder, so the model sees only the
document, the complaint and the names of failing tests. It answers with exact edits; each edit's old text must occur
exactly once, so the rest of the document stays byte for byte. Not imported by debugger_fix: the core stays offline.
"""

import json
import re
import subprocess
import tempfile

PROMPT = """You fix documentation bugs. Below are one Markdown document and one user's complaint about it.
Reply with only a JSON array of edits that fix the complaint, each {{"old": "...", "new": "..."}}. Copy each old text
exactly from the document, long enough to occur exactly once. Use the fewest and smallest edits; change nothing else.
Reply [] if no change is warranted or if the right fix needs information that is not in the document.
{feedback}
Complaint: {issue}

Document:
{document}"""


def _edits(reply):
    text = reply.strip()
    if fenced := re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.S):
        text = fenced[1]
    try:
        edits = json.loads(text)
    except ValueError:
        return None
    if not isinstance(edits, list) or not all(
        isinstance(e, dict) and set(e) == {"old", "new"} and all(isinstance(v, str) for v in e.values()) and e["old"]
        for e in edits
    ):
        return None
    return edits


def claude_writer(model=None, timeout=600, run=subprocess.run):
    """Return write(document, issue, feedback) for prove(). It returns the edited document, or None."""

    def write(document, issue, feedback):
        note = ("An earlier proposal still failed these tests: " + ", ".join(feedback) + ". Propose a different fix.\n") if feedback else ""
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
        out = document
        for e in edits:
            if out.count(e["old"]) != 1:
                return None
            out = out.replace(e["old"], e["new"], 1)
        return out if out != document else None

    return write
