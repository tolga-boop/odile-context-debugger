"""Verify paired trials and render the public static viewer and Markdown comparison."""
from collections import defaultdict
from hashlib import sha256
from itertools import combinations
from pathlib import Path
import json

HERE=Path(__file__).resolve().parent
def read(p):
    return json.loads(p.read_text())
def lines(p):
    return [json.loads(x) for x in p.read_text().splitlines() if x]
def render():
    cases=[]
    markdown=["# Passage-by-passage results", "",
              "A = pre-fix implementation, B = pre-fix neighboring tests, C = documentation. "
              "Each cell represents two greedy generations. A failed target and a missing applicable edit are recorded separately.", ""]
    for f in sorted((HERE/"cases").glob("*.json")):
        case=read(f)
        key=case["case"]
        free=read(HERE/"free-oracles"/key/"results.json")
        choices=read(HERE/"oracles"/key/"results.json")["outcomes"]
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
                    assert r["fixture_sha256"]==sha256(f.read_bytes()).hexdigest()
                    ids=''.join(r['ids'])
                    paired=(mode,ids,r["repeat"])
                    assert ranks.setdefault(paired,r["user_text_sha256"])==r["user_text_sha256"]
                    if mode=="free":
                        g=grades[r["prompt_sha256"]+str(r["repeat"])]
                        assert g["model_key"]==model and g["ids"]==r["ids"]
                        result=g["outcome"]
                        reason=g["applicability"]
                    else:
                        result=choices.get(r["choice"])
                        reason="selected "+str(r["choice"]) if result else "invalid choice"
                    if result is None: verdict="no edit" if mode=='free' else "invalid choice"
                    elif "error" in result: verdict="unassessed"
                    elif not result["failed_tests"]: verdict="clean"
                    elif result["target_passed"]: verdict="target passed; suite failed"
                    else: verdict="target failed"
                    group[ids].append(dict(verdict=verdict,reason=reason,result=result,answer=r["answer"],seconds=r["seconds"],repeat=r["repeat"]))
                assert len(group)==8 and all({r["repeat"] for r in rs}=={1,2} and len(rs)==2 for rs in group.values())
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
        cases.append(dict(key=key,issue=case["issue"],chunks=case["chunks"],choices=case['choices'],states=states))
    (HERE/'RESULTS.md').write_text('\n'.join(markdown)+'\n')
    template=(HERE/'viewer.html.in').read_text()
    (HERE.parent/'index.html').write_text(template.replace('EVIDENCE_DATA',json.dumps(cases).replace('<','\\u003c')))
if __name__=="__main__":
    render()
