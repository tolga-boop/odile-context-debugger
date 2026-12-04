"""Replay the same observed test feedback with or without adjacent source."""
import argparse
import json
from pathlib import Path
import time

import mlx.core as mx
from mlx_lm import generate, load
from mlx_lm.sample_utils import make_sampler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path, help="Follow-up fixture containing A, B and D")
    parser.add_argument("captures", type=Path, help="Original capture JSONL")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    fixture = json.loads(args.fixture.read_text())
    ab_answers = {r["answer"] for r in map(json.loads,args.captures.read_text().splitlines())
                  if r["ids"] == ["A", "B"]}
    if len(ab_answers) != 1:
        parser.error("Expected one repeatable AB answer")
    first_answer = ab_answers.pop()
    assert [c["id"] for c in fixture["chunks"]] == ["A", "B", "D"]
    model_path = (Path.home()/".cache/huggingface/hub"/
                  ("models--"+fixture["model"].replace("/", "--"))/"snapshots"/fixture["revision"])
    if not model_path.is_dir():
        parser.error("Model snapshot required locally")
    model, tokenizer = load(str(model_path))
    def ask(text, limit):
        prompt = tokenizer.apply_chat_template([dict(role="user", content=text)], tokenize=False,
                                               add_generation_prompt=True)
        return generate(model, tokenizer, prompt=prompt, max_tokens=limit,
                        sampler=make_sampler(temp=0), verbose=False)
    ask("Reply OK.", 4)
    with args.output.open("x") as output:
        for repeat in (1, 2):
            for chunks in (fixture["chunks"][:2], fixture["chunks"]):
                snippets = "\n".join(c["path"]+"\n"+c["body"] for c in chunks)
                text = (fixture["issue"] + "\nRetrieved pre-fix snippets:\n" + snippets +
                        "\nPrevious edit:\n" + first_answer +
                        "\nObserved: test_count_distinct_expression passed; test_count_star failed."
                        "\nReturn one corrected edit against the original pre-fix code that fixes the "
                        "issue and preserves COUNT(*) behavior. Return JSON with path, old, new "
                        "(exact unique verbatim substring). No markdown. If insufficient reply UNKNOWN.")
                mx.clear_cache()
                mx.reset_peak_memory()
                start = time.perf_counter()
                answer = ask(text, 240)
                row = dict(ids=[c["id"] for c in chunks], repeat=repeat, answer=answer,
                           seconds=time.perf_counter()-start, peak_mlx_gib=mx.get_peak_memory()/2**30)
                output.write(json.dumps(row)+"\n")
                output.flush()
                print(row["ids"], repeat, round(row["seconds"], 2), flush=True)


if __name__ == "__main__":
    main()
