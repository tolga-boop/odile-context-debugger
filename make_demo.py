"""Build a self-contained viewer of recorded evidence. No network requests."""
import json
from pathlib import Path

root = Path(__file__).resolve().parent
cases = []
for label, fixture, folder in [
    ("Original retrieval", "fixture.json", "original"),
    ("Adjacent implementation", "followup_fixture.json", "adjacent")
]:
    f = json.loads((root / fixture).read_text())
    evidence = [json.loads(line) for line in (root/folder/"evidence.jsonl").read_text().splitlines()]
    cases.append(dict(label=label, chunks=f["chunks"], runs=evidence, issue=f["issue"]))
page = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Odile · Context debugger</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f7f6f1;color:#172821;font:16px/1.5 'DM Sans',system-ui,sans-serif}main{max-width:950px;margin:auto;padding:32px 22px 60px}header{border-bottom:2px solid #244737;padding-bottom:10px}h1{font:clamp(2.2rem,6vw,3.6rem)/1.05 Georgia,serif;max-width:840px;margin:32px 0 12px}p{max-width:77ch}h2{font-size:1.25rem;margin-bottom:8px}fieldset{border:1px solid #a6b0a8;margin:18px 0;padding:14px}label{display:block;cursor:pointer;margin:6px 0}input{accent-color:#165537;width:18px;height:18px;vertical-align:middle}select{font:inherit;padding:5px;max-width:100%}code,pre{font:14px/1.5 ui-monospace,monospace}pre{background:#18362d;color:white;padding:15px;border-radius:5px;white-space:pre-wrap;overflow-wrap:anywhere}summary{cursor:pointer}article{border-left:4px solid #497158;padding-left:15px}small{color:#375143}#chunks label{overflow-wrap:anywhere}footer{margin-top:28px;border-top:1px solid #abb4ac}</style>
<main><header><strong>Odile Labs</strong> · Context debugger</header><h1>Which passages reproduced the broken edit?</h1>
<p>In Django #10880, a model fixed a missing space in a SQL expression and introduced an unwanted space in <code>COUNT(*)</code>. Change the passages below to inspect the recorded model reply and the tests for that combination.</p>
<label>Experiment <select id="experiment"><option>Original retrieval</option><option>Adjacent implementation</option></select></label>
<fieldset><legend>Passages shown to the model</legend><div id="chunks"></div></fieldset>
<article aria-live="polite"><h2 id="outcome"></h2><p id="detail"></p><small id="rep"></small></article>
<h2>Model reply</h2><pre id="answer"></pre><details><summary>Read the selected passages</summary><pre id="snips"></pre></details>
<footer><p>Controls: the unedited tree failed the new test. The upstream repair passed all 66 aggregation tests. This viewer replays local evidence from one stock Qwen3 4B checkpoint, one bug and two greedy calls per combination.</p></footer></main>
<script type="application/json" id="data">DATA_PLACEHOLDER</script><script>
const data=JSON.parse(document.getElementById('data').textContent);
const el=id=>document.getElementById(id);
function run(){
 const c=data[el('experiment').selectedIndex];
 const chosen=c.chunks.filter((_,i)=>el('c'+i).checked);
 const rows=c.runs.filter(r=>r.ids.join('|')===chosen.map(x=>x.id).join('|'));
 const r=rows[0];
 el('outcome').textContent=({no_edit:'No applicable edit',target_failed:'The original bug remains',regression:'Bug test passed · existing test failed',clean:'Target and comparison suite passed',error:'Execution inconclusive',unassessed:'Outside the testable edit scope'})[r.status];
 el('detail').textContent=r.suite_total ? (r.suite_total-r.failed_tests.length)+'/'+r.suite_total+' tests passed. '+r.failed_tests.join(', ') : r.detail;
 el('rep').textContent=rows.length+' recordings · '+new Set(rows.map(x=>x.answer)).size+' distinct replies';
 el('answer').textContent=r.answer;el('snips').textContent=chosen.map(x=>x.path+' · line '+x.line+'\u005cn'+x.body).join('\u005cn\u005cn') || 'No retrieved passages.';
}
function setup(){
 const c=data[el('experiment').selectedIndex];el('chunks').replaceChildren();
 c.chunks.forEach((chunk,i)=>{const label=document.createElement('label'),box=document.createElement('input');box.type='checkbox';box.id='c'+i;box.checked=true;box.onchange=run;label.append(box,' '+chunk.id+' · '+chunk.path+' · line '+chunk.line);el('chunks').append(label);});run();
}
el('experiment').onchange=setup;setup();</script></html>"""
(root/"demo.html").write_text(page.replace("DATA_PLACEHOLDER",json.dumps(cases).replace("<","\\u003c")))
