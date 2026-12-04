"""Replace the third ranked passage with the next 45 lines after passage A."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original_fixture", type=Path)
    parser.add_argument("source_root", type=Path)
    parser.add_argument("output_fixture", type=Path)
    args = parser.parse_args()
    fixture = json.loads(args.original_fixture.read_text())
    first, second, third = fixture["chunks"]
    if [c["id"] for c in [first, second, third]] != ["A", "B", "C"]:
        parser.error("Requires original A/B/C fixture")
    source = (args.source_root / first["path"]).read_text().splitlines()
    start = first["line"] - 1
    end = start + len(first["body"].splitlines())
    if source[start:end] != first["body"].splitlines() or len(source) < end + 45:
        parser.error("First passage or following lines differ from expected snapshot")
    fixture["chunks"] = [first, second, dict(id="D", path=first["path"], line=end+1,
                                             body="\n".join(source[end:end+45]))]
    fixture["selection_rule"] = ("A and B unchanged; replace C with 45 source lines immediately "
                                 "after A in its pre-fix file. No reference patch in selection.")
    fixture["prior_answer_note"] = "Historical ABC response; ABD is a different full prompt."
    with args.output_fixture.open("x") as output:
        json.dump(fixture, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
