"""Replay a fixed code-edit prompt across all subsets of its retrieved passages."""
import argparse
import itertools
import json
from pathlib import Path
import time

import mlx.core as mx
from mlx_lm import generate, load
from mlx_lm.sample_utils import make_sampler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = json.loads(args.fixture.read_text())
    chunks = data["chunks"]
    assert len(chunks) == 3 and len({c["id"] for c in chunks}) == 3
    snapshot = (Path.home() / ".cache/huggingface/hub" /
                ("models--" + data["model"].replace("/", "--")) /
                "snapshots" / data["revision"])
    if not snapshot.is_dir():
        parser.error(f"Local model snapshot required: {snapshot}")
    model, tokenizer = load(str(snapshot))
    def ask(text, limit):
        prompt = tokenizer.apply_chat_template(
            [{"role": "user", "content": text}], tokenize=False, add_generation_prompt=True)
        return generate(model, tokenizer, prompt=prompt, max_tokens=limit,
                        sampler=make_sampler(temp=0), verbose=False)

    ask("Reply OK.", 4)
    instruction = ("Fix this Django issue with a single source edit. Return JSON with path, old, new "
                   "(exact unique verbatim substring, include indentation only when needed). "
                   "No markdown. If insufficient reply UNKNOWN.\n")
    full_replayed = []
    with args.output.open("x") as output:
        for repeat in (1, 2):
            for size in range(len(chunks) + 1):
                for selected in itertools.combinations(chunks, size):
                    ids = [c["id"] for c in selected]
                    snippets = "\n".join(c["path"] + "\n" + c["body"] for c in selected)
                    text = instruction + data["issue"] + "\nRetrieved snippets:\n" + snippets
                    mx.clear_cache()
                    mx.reset_peak_memory()
                    start = time.perf_counter()
                    answer = ask(text, 240)
                    elapsed = time.perf_counter() - start
                    row = dict(ids=ids, repeat=repeat, answer=answer, seconds=elapsed,
                               peak_mlx_gib=mx.get_peak_memory() / 2**30)
                    output.write(json.dumps(row) + "\n")
                    output.flush()
                    if size == len(chunks):
                        full_replayed.append(answer == data["prior_answer"])
                    print(repeat, "".join(ids) or "(empty)", f"{elapsed:.2f}s", flush=True)
    print(f"Full prompt matches historical answer: {sum(full_replayed)}/2")


if __name__ == "__main__":
    main()
