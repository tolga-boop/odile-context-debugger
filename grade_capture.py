"""Grade saved local generations on the Django case, then emit reviewable evidence."""
import argparse
import json
from pathlib import Path

from context_report import analyze
from django_case import DjangoCase


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('audit_dir', type=Path)
    p.add_argument('fixture', type=Path)
    p.add_argument('captures', type=Path)
    p.add_argument('output_dir', type=Path)
    args = p.parse_args()
    fixture = json.loads(args.fixture.read_text())
    if fixture["case"] != "django__django-10880":
        p.error("This executable oracle supports Django #10880 only")
    case = DjangoCase(args.audit_dir)
    controls = {name: case.control(name) for name in ("unedited","reference")}
    if (controls["unedited"]["failed_tests"] != ["test_count_distinct_expression"]
        or controls["reference"]["status"] != "clean"):
        raise RuntimeError(f"Baseline or reference failed verification: {controls}")
    rows = []
    for line in args.captures.read_text().splitlines():
        record = json.loads(line)
        verdict = case.grade(record['answer'])
        if verdict['status'] == 'error' and verdict['detail'].startswith('Unassessed:'):
            verdict['status'] = 'unassessed'
        rows.append({**record, **verdict})
    report = analyze(fixture["chunks"], rows)
    args.output_dir.mkdir(parents=True, exist_ok=False)
    (args.output_dir / 'controls.json').write_text(json.dumps(controls, indent=2))
    (args.output_dir / 'evidence.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))
    (args.output_dir / 'report.md').write_text(report)
    print(report)


if __name__ == '__main__':
    main()
