"""Verify paired trials and render the public static viewer and Markdown comparison."""
from collections import defaultdict
from hashlib import sha256
from itertools import combinations
from pathlib import Path
import json

if __package__:
    from .oracle import parse_suite
else:
    from oracle import parse_suite

HERE=Path(__file__).resolve().parent
def read(p):
    return json.loads(p.read_text())
def lines(p):
    return [json.loads(x) for x in p.read_text().splitlines() if x]
def verify_result(log, result, target, names=None):
    parsed, actual = parse_suite(log, result["exit_code"], target, include_names=True)
    if names is not None and actual != names:
        raise ValueError("Test names changed")
    if any(parsed[k] != result[k] for k in ("suite_total", "failed_tests", "target_passed")):
        raise ValueError("Recorded verdict disagrees with test log")
    return actual


def recorded_choice(row, choices):
    answer = row["answer"].strip()
    key = answer if answer in choices else None
    if row["choice"] != key:
        raise ValueError("Recorded choice disagrees with the raw answer")
    return choices.get(key)


def pair_effects(group, ids="ABC"):
    """Compare four cells with identical background passages and two stable trials each."""
    stable = {}
    for key, rows in group.items():
        if len(rows) != 2 or {r["repeat"] for r in rows} != {1, 2}:
            continue
        values = [r["result"] for r in rows]
        if any(not v or "error" in v for v in values):
            continue
        signatures = {(v["suite_total"], v["target_passed"], tuple(sorted(v["failed_tests"]))) for v in values}
        if len(signatures) == 1:
            stable[key] = signatures.pop()
    effects = []
    for base in stable:
        for a, b in combinations([i for i in ids if i not in base], 2):
            masks = ["".join(k for k in ids if k in base + extra) for extra in ("", a, b, a + b)]
            if not all(m in stable for m in masks):
                continue
            total, _, failed = stable[masks[-1]]
            if failed and total > 0 and all(stable[m] == (total, True, ()) for m in masks[:3]):
                effects.append(dict(pair=[a, b], masks=masks, failed=list(failed),
                                    scores=[total] * 3 + [total-len(failed)], total=total))
    return effects


def render():
    cases=[]
    markdown=["# Passage-by-passage results", "",
              "A = pre-fix implementation, B = pre-fix neighboring tests, C = documentation. "
              "Each cell represents two greedy generations. A failed target and a missing applicable edit are recorded separately.", ""]
    for f in sorted((HERE/"cases").glob("*.json")):
        case=read(f)
        key=case["case"]
        free=read(HERE/"free-oracles"/key/"results.json")
        oracle=read(HERE/"oracles"/key/"results.json")
        choices=oracle["outcomes"]
        if oracle["target"] != case["target"]:
            raise ValueError("Target mismatch")
        inventory = None
        for folder, records in [
            ("oracles", list(choices.values())),
            ("free-oracles", [free["baseline"], free["reference"], *(r["outcome"] for r in free["rows"])]),
        ]:
            for result in records:
                if result is None or "error" in result:
                    continue
                log = result["log"]
                if not log.endswith(".log") or Path(log).name != log:
                    raise ValueError("Invalid log name")
                inventory = verify_result((HERE/folder/key/log).read_text(), result, case["target"], inventory)
        baseline=free["baseline"]
        assert free["reference"]["failed_tests"]==[] and not baseline["target_passed"]
        grades={r["prompt_sha256"]+str(r["repeat"]):r for r in free["rows"]}
        assert len(grades)==32
        markdown += ["## "+key, "", case["issue"].splitlines()[0], ""]
        for passage in case['chunks']:
            start=passage['line']
            url=f"https://github.com/{case['repo']}/blob/{case['base_commit']}/{passage['path']}#L{start}"
            markdown.append(f"- {passage['id']} · [{passage['path']}, line {start}]({url})")
        markdown.append('')
        ranks={}
        states={}
        for model in ("gemma","qwen"):
            for mode in ("free","choice"):
                group=defaultdict(list)
                for r in lines(HERE/"runs"/f"{mode}-{model}-{key}.jsonl"):
                    if (r["fixture_sha256"] != sha256(f.read_bytes()).hexdigest()
                            or (r["case"], r["model_key"], r["mode"]) != (key, model, mode)):
                        raise ValueError("Wrong case, model, task or fixture")
                    ids=''.join(r['ids'])
                    paired=(mode,ids,r["repeat"])
                    if ranks.setdefault(paired,r["user_text_sha256"])!=r["user_text_sha256"]:
                        raise ValueError("Models received different requests")
                    if mode=="free":
                        g=grades[r["prompt_sha256"]+str(r["repeat"])]
                        if (g["model_key"],g["ids"],g["fixture_sha256"]) != (model,r["ids"],r["fixture_sha256"]):
                            raise ValueError("Raw answer and grade identify different runs")
                        result=g["outcome"]
                        reason=g["applicability"]
                    else:
                        result=recorded_choice(r, choices)
                        reason="selected "+str(r["choice"]) if result else "invalid choice"
                    if result is None: verdict="no edit" if mode=='free' else "invalid choice"
                    elif "error" in result: verdict="unassessed"
                    elif not result["failed_tests"]: verdict="clean"
                    elif result["target_passed"]: verdict="target passed; suite failed"
                    else: verdict="target failed"
                    group[ids].append(dict(verdict=verdict,reason=reason,result=result,answer=r["answer"],seconds=r["seconds"],repeat=r["repeat"]))
                if len(group)!=8 or any({r["repeat"] for r in rs}!={1,2} or len(rs)!=2 for rs in group.values()):
                    raise ValueError("Missing or duplicated trials")
                states[model+'-'+mode]=group
        masks=[''.join(s) for n in range(4) for s in combinations("ABC",n)]
        def short(group,mask):
            labels=set()
            for row in group[mask]:
                result=row['result']
                if result and 'suite_total' in result:
                    total=result['suite_total']
                    labels.add(f"{total-len(result['failed_tests'])}/{total} passed")
                else:
                    labels.add(row['verdict'])
            return next(iter(labels)) if len(labels)==1 else 'unstable'

        markdown+=["| Passages | Gemma free | Qwen free | Gemma choice | Qwen choice |","|---|---|---|---|---|"]
        for mask in masks:
            markdown.append('| '+' | '.join([mask or '∅']+[short(states[k],mask) for k in ('gemma-free','qwen-free','gemma-choice','qwen-choice')])+' |')
        markdown+=['','### Single-passage changes between executable test outcomes','']
        def signature(row):
            result=row['result']
            if not result or 'error' in result: return None
            return result['target_passed'],tuple(sorted(result['failed_tests']))
        for tag,group in states.items():
            effects=[]
            for mask in masks:
                for char in 'ABC':
                    if char in mask:continue
                    other=''.join(sorted(mask+char))
                    left={signature(r) for r in group[mask]}
                    right={signature(r) for r in group[other]}
                    if len(left)==len(right)==1 and None not in left|right and left!=right:
                        gained=set(left.pop()[1])
                        remaining=set(right.pop()[1])
                        delta=[name.rsplit('.',1)[-1]+' began passing' for name in sorted(gained-remaining)]
                        delta.extend(name.rsplit('.',1)[-1]+' began failing' for name in sorted(remaining-gained))
                        effects.append(f"{mask or '∅'} → {other} ({', '.join(delta)})")
            markdown.append('- **'+tag+'**: '+(', '.join(effects) if effects else 'No confirmed test-to-test flip.') )
        markdown+=['']
        pairs = [dict(tag=tag, **effect) for tag, group in states.items() for effect in pair_effects(group)]
        markdown += ["### Failures that require both passages", ""]
        for pair in pairs:
            names = ", ".join(t.rsplit(".", 1)[-1] for t in pair["failed"])
            proof = ", ".join(f"{mask or '∅'} {score}/{pair['total']}" for mask, score in zip(pair["masks"], pair["scores"]))
            markdown.append(f"- **{pair['tag']}** · {proof}. Only the combination fails {names} in this comparison.")
        if not pairs:
            markdown.append("No pair met the four-way test in both repeats.")
        markdown.append("")
        cases.append(dict(pairs=pairs,key=key,issue=case["issue"],chunks=case["chunks"],choices=case['choices'],states=states))
    (HERE/'RESULTS.md').write_text('\n'.join(markdown)+'\n')
    template=(HERE/'viewer.html.in').read_text()
    (HERE.parent/'index.html').write_text(template.replace('EVIDENCE_DATA',json.dumps(cases).replace('<','\\u003c')))
if __name__=="__main__":
    render()
