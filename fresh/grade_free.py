"""Apply literal source edits only in a temporary public checkout. Run Django in an isolated container."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from oracle import parse_suite, patch


def edit(root, answer):
    text = answer.strip()
    if text.upper() == "UNKNOWN":
        return "abstained", None, None
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.S)
    try:
        obj = json.loads(fenced[1] if fenced else text)
        if not all(isinstance(obj[k], str) for k in ("path", "old", "new")):
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        return "malformed", None, None
    path = Path(obj["path"])
    if path.is_absolute() or ".." in path.parts or path.parts[:1] not in {("django",),("docs",)}:
        return "outside_source_or_missing_path", None, None
    f = (root / path).resolve()
    if not f.is_relative_to(root.resolve()) or not f.is_file() or f.suffix not in {".py",".rst",".txt"}:
        return "outside_source_or_missing_path", None, None
    before = f.read_text()
    if not obj["old"] or before.count(obj["old"]) != 1:
        return "old_text_not_unique_or_absent", None, None
    if obj["new"] == obj["old"]:
        return "no_change", None, None
    return "applied", str(path), before.replace(obj["old"],obj["new"],1)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("fixture","snapshot","runs","output"):
        p.add_argument(name,type=Path)
    p.add_argument("--image",default="odile-context-test:py39")
    a=p.parse_args()
    c=json.loads(a.fixture.read_text())
    source=(a.snapshot/c["source_path"]).read_bytes()
    if hashlib.sha256(source).hexdigest()!=c["source_sha256"]:
        raise ValueError("Source revision mismatch")
    a.output.mkdir(parents=True,exist_ok=False)
    image=subprocess.check_output(["docker","image","inspect",a.image,"--format","{{.Id}}"],text=True).strip()
    cache={}
    def test(folder):
        name=hashlib.sha256(str(folder).encode()).hexdigest()[:12]
        args=["docker","run","--rm","--name","odile-case-"+name,"--network","none","--read-only",
              "--cap-drop","ALL","--security-opt","no-new-privileges","--user","65534:65534",
              "--memory","512m","--pids-limit","64","--cpus","1","--tmpfs","/tmp:rw,nosuid,size=64m",
              "--mount",f"type=bind,source={folder},target=/case,readonly","-e","PYTHONPATH=/case",
              image,"python","tests/runtests.py","--parallel","1","-v","2",c["suite"]]
        try:
            proc=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=90)
        except subprocess.TimeoutExpired:
            subprocess.run(["docker","rm","-f","odile-case-"+name],capture_output=True)
            return {"error":"Timed out"}, "Timed out"
        try:
            return parse_suite(proc.stdout,proc.returncode,c["target"]),proc.stdout
        except ValueError as err:
            return {"error":str(err)},proc.stdout
    # The home volume is shared with Docker Desktop and Colima on macOS.
    with tempfile.TemporaryDirectory(dir=Path.home()) as tmp:
        folder=Path(tmp)/'django'
        shutil.copytree(a.snapshot,folder,ignore=shutil.ignore_patterns(".git","__pycache__","*.pyc"))
        patch(folder,c["test_patch"])
        def measure(key):
            res,log=test(folder)
            (a.output/(key+".log")).write_text(log.replace(str(Path.home()),"<home>"))
            res["log"]=key+".log"
            return res
        baseline=measure("unedited")
        patch(folder,c["patch"])
        ref=measure("reference")
        subprocess.run(["git","apply","-R","--whitespace=nowarn","-"],input=c["patch"],text=True,cwd=folder,check=True)
        if baseline.get("target_passed") is not False or ref.get("failed_tests")!=[] or ref["suite_total"]!=baseline["suite_total"]:
            raise ValueError(f"Invalid controls; see {a.output}")
        rows=[]
        for file in sorted(a.runs.glob("free-*-"+c["case"]+".jsonl")):
            for raw in file.read_text().splitlines():
                r=json.loads(raw)
                status,path,new=edit(folder,r["answer"])
                record={k:r[k] for k in ("ids","repeat","model_key","prompt_sha256","fixture_sha256")}
                record.update(applicability=status, outcome=None)
                if path:
                    f=folder/path
                    key=hashlib.sha256((path+"\0"+new).encode()).hexdigest()
                    if key not in cache:
                        original=f.read_bytes()
                        try:
                            f.write_text(new)
                            cache[key]=measure(key)
                        finally:
                            f.write_bytes(original)
                    record["outcome"]=cache[key]
                rows.append(record)
        if len(rows)!=32:
            raise ValueError(f"Expected 32 free generations, got {len(rows)}")
    (a.output/"results.json").write_text(json.dumps(dict(image=image,case=c["case"],baseline=baseline,reference=ref,rows=rows),indent=2)+"\n")

if __name__=="__main__":
    main()
