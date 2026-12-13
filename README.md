# Odile Context Debugger

Which retrieved passage changes whether a generated patch passes a real test? Download this repository and open **[index.html](index.html)** in a browser. Pick a Django bug, toggle one passage, and compare the raw edits from Gemma 3 4B and Qwen3 4B. The viewer works offline. The [results table](fresh/RESULTS.md) lists every subset and identifies single-passage changes between executed test outcomes.

Select **Replay a failure** to compare four recorded results for the same model and task. For the decimal bug, Gemma chose a passing edit with neither passage, either passage alone, and a failing edit with both A and C. B and C show the same effect. Both pairs involve the same bug. The report checks both repeats and verifies the names and outcomes against the saved test logs. It skips any comparison without four executable, stable results.

## Check an instruction in your own guide

Run `python3 debugger_fix.py guide.md "Replace --old-mode with --new-mode"` to preview a change. By default the local tool only reads the document. It previews a diff or identifies suspect lines. It can trace broken links in tables and flag conflicting copies of a section for review. It repairs an in-page link whose address differs from exactly one heading only by a regular plural, and a broken copy of a link when every working link with the same label points to one section whose address is a near match. It only suggests removing a repeated section if its contents match. It does not install anything, write to the guide, run project commands or download a model.

For a Python syntax error, the debugger can preview a single mistaken `//` comment marker when the original example fails to parse and the corrected example parses. It never runs the example. It also checks for instructions that contradict an adjacent command and for expected findings that a rule table explicitly suppresses. When the report names a section with missing command paths, the debugger can point to those commands. For an incomplete options table, it can point to the table and the separate list of choices. Review these hints against the project before editing.

For two narrow checks you can give the debugger one extra local reference from the same revision as the guide. It reads this file as text. It never imports the provider, runs the examples or passes the reference to the model.

- **Missing input directories.** Supply the complete list of tracked paths relative to the project root, one per line (`git ls-files`). The guide must show a single command and a batch command in the named section, the same batch command using an example folder elsewhere, and numbered output naming the first sample. The suggested sample must exist in the list. A list can show that a path exists, but it shows that one is missing only if it is complete. So the list must also contain every other path the guide relies on: each sample its numbered output names, each file it copies with `cp`, and the module the commands run with `python -m`. For `python -m pkg.tool`, the check looks for `pkg/tool.py` or `pkg/tool/__main__.py`, including under `src/` or a monorepo prefix. Other files inside the package do not establish that it can run. If one of them is absent, or nothing besides the sample can be checked, the preview prints "Needs review" with the absent paths and the possible edit, and suggests nothing. A list that names the old path gives no edit.
- **Missing CLI provider.** Supply the Python module for that provider. This check supports tables with two matching CLI rows and an option list with exactly one extra entry. It looks for agreeing details about the local binary, login, default model and override in the source and documentation. Unsupported layouts stay unresolved.

```sh
python3 debugger_fix.py guide.md "The command input paths under Compare output are missing. Use the built-in samples." --reference tracked-files.txt
python3 debugger_fix.py guide.md "Fill the missing CLI row in the provider table." --reference provider.py
```

In Python pass the content as the optional `reference=` keyword to `propose`, `suspect_lines`, `assisted`, `diagnose` or `explain`. `explain` returns the status (`suggested`, `review` or `none`), the edit, the reason, and the guide lines, reference facts and gaps behind it; so far only the missing-input check reports its evidence. The preview cannot verify that the reference is complete or came from the same revision; it checks only that the list agrees with the guide. For an inserted row, the reported line number points to its location in the proposed document.

### Prove a proposed fix with your own test

`prove(document, issue, check, write)` returns a proposed edit only if it passes your check twice while the original fails it twice. `write(document, issue, feedback)` is any proposer (a model, a person or `propose`) and returns the edited document or `None`; `check(text)` runs your tests on a disposable copy and returns `{test_id: passed}`. An edit is proved when the original fails the same way twice, the proposal passes every test, undoing any one of its changes makes a test fail or alters no byte, the original fails again and the proposal passes again. Pass `trim=False` to `prove` or `repair` when your check runs the document as code: the proposal is then kept whole and no change is undone, because a passing test cannot show that a change to running code is needless (the report carries `kept_whole`). A check object can say the same once by setting `runs_code = True` on its class, as the checks made by `generated_checks.generate` do; `trim=True` overrides it. The 60-change limit and the refusal of a rewrite that cannot be matched line to line apply either way. Your check decides what is accepted; it cannot show that an edit is right where it does not look.

For Python modules recognized by their definitions, imports or assignments, the debugger tests edits within the same multiline comprehension, conditional expression or boolean expression together. This keeps a generator’s value and filter together. Inside a Python while loop, a temporary assignment and an immediately following item or attribute update that uses it are tested together. Testing just the calculation can stall the loop. Markdown-specific checks apply to documents. Other changes are taken line by line where old and new lines can be matched one to one (a changed block is searched for like lines up to 400 line pairs). One the tests pass without is dropped, and that repeats on the text as it then stands until none can be dropped; a removed line the tests do not need removed is put back on its own line. A stretch that is still part of the edit after that, changes its number of lines and could not be matched one to one is refused: nothing shows which of its lines had to change, so lines are to be changed in place and whole lines added or removed. A proposal with more than 60 line changes, as this module's own line diff counts them, is refused; a proposal that needs more than 240 trial runs of your check ends as inconclusive. `attempts` is 1 or 2: one proposal and at most one retry. The retry receives the names of the tests that still fail, or one `Note`: the debugger's own reason for refusing an edit that passed, made from the document and the proposal, never from an answer. If on any run the check raises, returns something that cannot be read as `{name: bool}`, or changes its list of tests, the result is inconclusive and nothing more is tried. As a further guard, when the complaint is about repeated or duplicated entries and the edit removes one of several list entries that share a link, or a label within one list, and no identical copy of it stays, the removed entry is tried in the place of each of those entries that stays, and the edit is refused if the check accepts any of those or if none of them stays. The guard is best effort: it is there to refuse, never to certify, it does not catch every such removal, and when several lists carry the same label, moving an entry past a blank line can make it refuse a correct edit. It also checks inline command formatting and YAML field values. `claude_writer()` in `claude_writer.py` is a ready writer: headless Claude Code on your own login, with tools, MCP servers and settings off, in an empty temporary folder, answering with exact edits, each found exactly once in the document it was shown and none overlapping. It is asked for its best guess even when the page does not hold the answer: the check is what turns a wrong guess down, so use this writer only with one. The core module stays offline; only the writer you pass talks to a model.

`repair(document, issue, check, write=None)` tries the debugger's own edit first: it is kept when `prove` proves it. `write` is asked only when there is no rule edit or the rule edit ended `unproved`, with the same proof and at most one retry, and only while the check still gives the original the results it gave at the start; if any run of the check was inconclusive, nothing more is asked. Nothing is asked when the original already passes. The report adds `proposer` (`"rules"`, `"writer"` or `None`) and what became of the rule edit. `propose()` on its own is an unchecked suggestion.

On Apple Silicon with the MLX packages and cached snapshots specified below, you can opt into local assistance for an unresolved link.

```sh
python3 debugger_fix.py guide.md "The dependencies link points to a missing section." --local-model qwen
```

Choose `qwen` or `gemma`. For a link with an unfamiliar label, the model has to copy the same existing heading twice with the choices in different orders. Disagreement leaves the link alone. The model loads only when needed and a missing cached snapshot causes an error. A consistent choice can still be wrong.

For a reproducible diagnosis, pass a trusted check to `diagnose` in [debugger_fix.py](debugger_fix.py). For example, the following check verifies an instruction and preserves a working control.

```python
from debugger_fix import diagnose

guide = "Launch with `--old-mode`.\nKeep the backup.\n"

def check(text):
    return {
        "launch": "`--new-mode`" in text and "--old-mode" not in text,
        "backup": "Keep the backup." in text,
    }

result = diagnose(guide, "Replace --old-mode with --new-mode", check)
assert result["status"] == "repaired" and result["lines"] == [1]
print([sum(run["tests"].values()) for run in result["runs"]])  # [1, 1, 2, 1, 2]
```

Use disposable copies. The callback must evaluate each supplied string afresh and return stable test names and Boolean results. It runs with your permissions, so use checks you trust. The debugger tests the original twice, tries a proposed edit or temporarily blanks ranked lines, restores the original and repeats a passing candidate. It rejects changes in the test list and inconsistent replays.

- **Repaired** means the proposed edit passed every check you supplied. Review the diff and the coverage of those checks before using it.
- **Isolated** means suppressing one line changed the result. The correct replacement may still be unknown.
- **Unresolved** means no candidate passed. **Inconclusive** means the check failed or gave inconsistent evidence. An **already passing** guide needs no intervention for these checks.

The editor recognizes explicit substitutions and a limited set of Markdown defects. It cannot infer missing product facts. Its line ranking is a search aid. The optional `assisted` function and `diagnose(..., ask=writer)` pass excerpts to your callback as `writer(question, max_tokens)`. Use a trusted local writer for private text. The viewer below replays a separate, fixed experiment.

### Generate checks for a text transformation

Use a trusted local harness that can run a public example on a disposable copy of each candidate. The caller supplies the original input and desired output. Build the checks before calling the writer.

```python
from debugger_fix import repair
from generated_checks import generate

def check_repair(document, issue, source, expected, render, writer, run_tests):
    check = generate(document, source, expected, render, regressions=run_tests)
    return check.probes, repair(document, issue, check, check.with_examples(writer))
```

`render(document, source, options)` returns a string for a deterministic result or `None` for an application exception. Raise on infrastructure errors. Keep untrusted candidate code in an isolated runner. The generator itself does no code execution or network access. The check labels include generated inputs and expectations, so use public examples when a remote writer receives retries.

If the reported example already passes, the debugger leaves the file alone. For a failing example, prefer `regressions=run_tests`. This callback takes the whole proposed file and returns a nonempty dictionary of test names to booleans. Run the existing project tests in their original configuration, including their assertions. Run them in isolation. Raise on infrastructure errors. The generator takes two readings of the original suite and requires consistent results with at least one passing test. A failure that predates the patch does not need to turn green. Missing or added tests invalidate a trial. The writer can see failing test names during a retry.

For simple Python expressions the generator also checks bracket padding on numeric and quoted keys and where a long two-word comparison wraps. It requires a matching syntax tree and the expected spacing or line-break pattern in the report. These are inferred checks. Review the generated examples for the formatter and style under test.

For Python formatter scoring code, `repair_formatter` offers one further local trial. Use it only with a sandboxed renderer and project tests. The normal `repair` entry point keeps its current budget.

```python
from generated_checks import generate, repair_formatter

check = generate(document, source, expected, render, regressions=run_tests)
result = repair_formatter(document, issue, check, writer)
```

The local trial requires two unsuccessful proposals. The second must fix some generated examples while keeping all earlier passes and the reported behavior. The checker looks for one call where the edit replaced an existing named weight with a conditional that retains the original fallback. It tries one integer already used at least twice in that parameter position, provided there is no competing integer literal. It changes only the new weight. It then verifies the combined edit against the original file, including project tests, trimming, undo and reapplication. The result carries the earlier attempts in `prior` when this trial runs. It uses no extra writer call. A passing result covers only the tested examples.

For paired formatter commands such as `# fmt: off` and `# fmt: on`, the generator can test an opening explanation on the closing command too. This checks that formatting resumes. It skips literal substitutions inside colon-delimited comment commands.

When an exact output is known to be correct, you can also supply `preserve` with a list of public input strings. For example, when fixing a parser that mistakes ordinary text for a table, include inputs that should still produce tables. Use the same options as the reported example. Choose cases where the current output is correct. This list is supplied by the caller. The generator cannot discover a project's tests on its own. Copying arbitrary old outputs can preserve the defect being fixed, especially when a test used different options.

For each distinct preservation input, the original must return the same string twice. An exception, unstable result or conflict with the reported input stops setup. The original outputs become required checks on the complete patch, every trial during trimming and the final replay. A failed check can inform the single retry. Include only examples and outputs that the writer is allowed to see.

For a pipe-separated paragraph misread as an HTML table, the generator also tries two positive cases with explicit separators. One has a blank separator cell. It keeps each case only if the original recognizes the table consistently. During Python trimming, a newly inserted `elif` that carries the old `else` body stays with the replacement fallback.

Boundary checks move discarded text to the beginning and end, remove a shared edge character or wrap a list across lines. They are included only if the original produces the intended result twice. The generator also checks repeated line breaks after an inline removal when the original preserves the extra break on clean text. For a spacing problem around inline markup it tries other punctuation pairs and requires the original to carry those marks through in the same way. It skips word substitutions inside colon-delimited comment directives. It screens generated HTML examples for changes to the sequence of recognizable tags. For a retry after a generated test fails, `with_examples` also supplies up to three other generated examples to preserve. It leaves the first prompt and the actual list of failing tests unchanged.

On a failing example the generator searches for nearby inputs that already produce the desired result. It also tries substitutions that pass through the original transform unchanged. These are inferred expectations. Review `check.probes`, especially when a changed word can also be syntax. Some inputs yield no extra checks. Independent tests remain necessary.

For Python formatters that preserve operators, prefixes and literal text, pass `variants=python_variants` from `generated_checks`. For isort, `variants=isort_variants` also covers equivalent skip directives and redundant aliases. The runner must merge the supplied option overrides into the example settings. The generic generator sends no tool-specific options. Above 4,096 characters the generator skips inferred variants. Explicit preservation examples still run.

## Two results you can replay

- **Empty form fields, Qwen writing an edit.** Start with implementation A and add form-field documentation C. An existing one-to-one test recovers, taking the suite from 3/5 to 4/5. The empty-field bug still fails.
- **Tiny decimals, Gemma selecting an edit.** Start with A, B or A+B and add the `floatformat` documentation C. The selected fix changes from option 3 to option 2 and the suite drops from 6/6 to 5/6. The failing assertion expects `0.000` and receives `1.234e-300`. Qwen picked the passing option for all eight subsets.

Across both bugs, 8 of 32 free-writing conditions yielded an applicable edit and none passed its entire suite. Every condition produced identical raw text on its second greedy run.

## What was measured

Two public historical bugs were new to this experiment, [Django #11163](https://github.com/django/django/pull/11163) and [#11206](https://github.com/django/django/pull/11206). A contains pre-fix implementation, B contains neighboring tests, and C contains documentation. Each model saw the same issue text and ordered snippets using its own chat template. Each answered twice, greedily, for all eight subsets, including the empty subset.

- **Write the edit from scratch.** The model can propose one literal file edit or abstain. Only an applicable edit reaches the tests. An absent edit and a test failure have distinct verdicts.
- **Select a prepared edit.** The model sees a path, the old text and candidate replacements. One option is the upstream fix and option 0 leaves the source alone. A clean selection measures recognition in this setup.

There are 128 captured replies across two bugs. The repeated runs and overlapping subsets do not provide 128 independent examples. The public issues could have been in model pretraining. Each verdict covers the named Django suite. Inclusion changes passage length and sometimes the position of the remaining text. The [fixtures](fresh/cases), [model replies and timings](fresh/runs), [free-edit test logs](fresh/free-oracles), and [candidate test logs](fresh/oracles) are included.

## Verify the recorded experiment

From the repository root, use Python 3.10 or later. The first two commands run the unit checks. The last checks fixture and prompt hashes, pairs repetitions and model arms, and rebuilds the results table and offline viewer from the captured evidence. No downloads or model calls are required.

```sh
python3 -m unittest test_context_report test_django_case test_debugger_fix
python3 -m unittest discover -s fresh -p 'test_*.py'
python3 fresh/report.py
```

## Independently reproduce the two new cases

The following commands assume a POSIX shell, Git, Python 3.10+ for the harness, Python 3.9 for the historical tests, and Docker with the user's home directory available for bind mounts. Regenerating answers also requires an Apple Silicon Mac and a recent Python compatible with the pinned MLX packages (e.g. Python 3.12). All commands start at the repository root. Each run writes to a new private directory under your home folder. Downloads are needed during setup.

```sh
work=$(mktemp -d "$HOME/context-replay.XXXXXX")
mkdir -p "$work/fresh/runs" "$work/fresh/oracles" "$work/fresh/free-oracles"
cp -R fresh/cases "$work/fresh/"
cp fresh/report.py fresh/oracle.py fresh/viewer.html.in "$work/fresh/"
cp demo.html "$work/"
git clone --filter=blob:none --no-checkout https://github.com/django/django.git "$work/upstream"
git -C "$work/upstream" worktree add --detach "$work/11163" e6588aa4e793b7f56f4cadbfa155b581e0efc59a
git -C "$work/upstream" worktree add --detach "$work/11206" 571ab44e8a8936014c22e7eebe4948d9611fd7ce
python3.9 -m venv "$work/test-env"
"$work/test-env/bin/python" -m pip install pytz==2026.2 sqlparse==0.5.5 asgiref==3.11.1
docker build -f fresh/Dockerfile -t odile-context-test:py39 fresh/
```

To **grade the bundled answers**, copy them into the new directory and skip ahead to “Run the controls and tests.”

```sh
cp fresh/runs/*.jsonl "$work/fresh/runs/"
```

To **generate new answers**, start with the empty runs directory from setup. Fetch these two revisions once. The inference command reads the cached weights and runs without network access to the model hub.

```sh
python3.12 -m venv "$work/mlx-env"
"$work/mlx-env/bin/python" -m pip install mlx==0.32.5 mlx-lm==0.32.2 transformers==5.24.1
export HF_HUB_CACHE="$work/model-cache"
"$work/mlx-env/bin/hf" download mlx-community/Qwen3-4B-Instruct-2507-4bit --revision 50d427756c6b1b2fe0c0a10f67fbda1fc8e82c1b
"$work/mlx-env/bin/hf" download mlx-community/gemma-3-4b-it-4bit --revision 93724907d4ed1745d2fe50baadf3b0b01a65abf2
HF_HUB_OFFLINE=1 "$work/mlx-env/bin/python" fresh/run_models.py --output-dir "$work/fresh/runs"
```

**Run the controls and tests.** For each historical checkout, the graders add the upstream regression test, verify that the unedited source fails the target, and verify that the reference repair passes the selected suite. The fixed candidates execute with the test environment above. Applicable free-form edits execute in disposable, unprivileged containers with the network disabled and the source mounted read-only. Repeat the commands with a new work directory for a second independent run.

```sh
for id in 11163 11206; do
  key="django__django-$id"
  casefile="$work/fresh/cases/$key.json"
  python3 fresh/oracle.py "$casefile" "$work/$id" "$work/test-env/bin/python" "$work/fresh/oracles/$key" || break
  python3 fresh/grade_free.py "$casefile" "$work/$id" "$work/fresh/runs" "$work/fresh/free-oracles/$key" || break
done
python3 "$work/fresh/report.py"
```

Open `$work/index.html` and compare `$work/fresh/RESULTS.md` with the checked-in [table](fresh/RESULTS.md). Compare verdicts, patch text and individual test failures. Generation speed depends on the machine. The raw records preserve the per-model rendered-prompt hash, shared user-message hash, fixture hash and package versions.

## Original one-model experiment

Open [demo.html](demo.html) for the original single-model study. Django [#10880](https://github.com/django/django/pull/10880) concerns missing whitespace when rendering an aggregate with DISTINCT and CASE. Stock Qwen3-4B-Instruct-2507 (4-bit MLX) saw the pre-fix issue and a selection of excerpts. Each experiment used all eight ordered subsets of three retrieved passages and two fresh greedy calls per subset. In the first experiment:

- A was the beginning of the aggregate implementation, B the expression documentation, and C the aggregation guide.
- A alone produced a replacement whose old text did not match the source. B alone edited documentation and the new target test still failed.
- A+B and A+B+C each produced the same applicable edit. Both passed the new bug test and broke the existing test for the exact SQL spelling of COUNT(*). The edit emitted COUNT( *). This is a regression against a real assertion; the experiment establishes no incorrect count returned to a user.
- The unedited control failed only the new target. The upstream fix passed all 66 tests.

A second experiment replaced C with D, the following 45 lines of the pre-fix implementation. This fixed location rule was chosen before running the second sweep. A+B and B+D each reproduced the regression; no subset generated a clean fix. A final check returned the failed test name, passing target name and previous edit to the model, with and without D. All four attempts repeated the same faulty replacement. See original/report.md, adjacent/report.md and feedback-evidence.jsonl.

These are 36 generations on **one previously identified bug**: 16 original, 16 adjacent and 4 feedback. Subsets overlap. Repetitions assess replay stability. Evidence is conditional on this checkpoint, task, token cap, prompt format and passage order. Length changes with inclusion. The reports establish an interaction in this setup; they do not establish that those passages are inherently harmful, that removing them repairs the code, or that all other possible edits would fail. The model may have encountered the public issue during pretraining.

### Reproduce the original experiment

1. **Analyze the saved evidence** on any machine with Python 3.10 or later. No model or dependencies required. The captured replies and executable verdicts are plain JSONL.

       python3 context_report.py fixture.json original/evidence.jsonl
       python3 context_report.py followup_fixture.json adjacent/evidence.jsonl

   To reduce the saved regression with the existing FailMin tool, see failmin_demo/README.md. This adapter reads evidence; it does not regenerate the edits.

2. **Run the tests on the captured edits.** The audit directory must contain the pristine Django tree at src10880, the supplied 10880.json (upstream and test patches), and a compatible Python in test-env/bin/python. A fresh Mac/Linux setup from the kit root:

       mkdir -p audit
       git clone --quiet https://github.com/django/django.git audit/src10880
       git -C audit/src10880 checkout --quiet --detach 838e432e3e5519c5383d12018e6c78f8ec7833c1
       cp 10880.json audit/
       python3.9 -m venv audit/test-env
       audit/test-env/bin/python -m pip install 'pytz==2026.6' 'sqlparse==0.5.5' 'asgiref==3.11.1'
       python3 grade_capture.py audit fixture.json captures.jsonl replay-original
       python3 grade_capture.py audit followup_fixture.json followup_captures.jsonl replay-adjacent

   Use an empty output directory name. The grader tests each applicable edit in a temporary copy. It supports this fixture's SQL spacing edits and two plain documentation files; other executable edits are marked unassessed. A changed target source or test patch fails the integrity check. The controls must yield the expected failure on the baseline and pass on the reference. Run this on trusted source checkouts only. Python 3.9.6 ran the historical Django tests on the development Mac; the above fresh-clone setup was not independently run on Linux.

3. **Regenerate the model answers** on an Apple Silicon Mac with the snapshot revision and package versions in fixture.json. Model weights must already be in the Hugging Face cache. MLX only runs the pretrained local weights; the grader never passes the upstream fix to the model.

       HF_HUB_OFFLINE=1 python capture.py fixture.json fresh.jsonl
       HF_HUB_OFFLINE=1 python capture.py followup_fixture.json fresh-adjacent.jsonl
       HF_HUB_OFFLINE=1 python feedback_check.py followup_fixture.json fresh.jsonl fresh-feedback.jsonl

### Related work

The contribution is an inspectable, executable case and evidence format. Retrieved-context minimization already exists. FailMin reproduces the same two-passage minimum using five cached lookups on this case. Recent work on stale code context used a static checker and explicitly described executable historical cases as future work; this Django case measures a different failure (passage interaction), with a real test oracle. [FailMin](https://github.com/xxPcy/failmin) · [When Retrieval Hurts Code Completion](https://arxiv.org/html/2605.14478v1) · [RepoShapley](https://aclanthology.org/2026.findings-acl.505/)

For maintainers of coding assistants, the useful question is whether a change to their context selector alters tested behavior, including regressions beyond the targeted issue. A credible public next milestone is a second maintainer independently reproducing the result. A plausible paid service is a private audit of a team's own failed patches with the same workflow. Neither external adoption nor revenue has been measured.

Django excerpts and patches retain their upstream license in DJANGO-LICENSE.txt. The issue and reference changes are from the public [Django pull request](https://github.com/django/django/pull/10880) and [SWE-bench Verified](https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified). No private chat excerpts or model weights are included.
