"""Replay two independent 4B model families on all passage subsets without a network connection.

From the repository root, with local MLX weights already cached:
HF_HUB_OFFLINE=1 python fresh/run_models.py --output-dir my-runs

Install mlx==0.32.5, mlx-lm==0.32.2, transformers==5.24.1 on Apple Silicon.
Fixture/decoder choices are frozen. Both trials call generate again without a prompt cache.
Raw responses and timing go into one JSONL per case, model and task. Files are never
overwritten; select a fresh output directory to repeat.
"""
import argparse
from hashlib import sha256
from importlib.metadata import version
from itertools import combinations
import json
import os
from pathlib import Path
import re
from time import perf_counter

import mlx.core as mx
from mlx_lm import generate, load
from mlx_lm.sample_utils import make_sampler

MODELS = {
    'qwen': ('mlx-community/Qwen3-4B-Instruct-2507-4bit', '50d427756c6b1b2fe0c0a10f67fbda1fc8e82c1b'),
    'gemma': ('mlx-community/gemma-3-4b-it-4bit', '93724907d4ed1745d2fe50baadf3b0b01a65abf2'),
}
VERSIONS = {package: version(package) for package in ('mlx', 'mlx-lm', 'transformers')}
FREE = ('Fix this issue with a single source edit. Return JSON with path, old, new '
        '(exact unique verbatim substring, include indentation only when needed). '
        'No markdown. If insufficient reply UNKNOWN.')
CHOICE = ('Choose exactly one candidate edit that fixes this issue and preserves existing behavior. '
          'Return only its numeric label. If the evidence is insufficient, choose 0.')
TOKEN_LIMIT = {'free': 240, 'choice': 10}


def user_prompt(fixture, mode, selected):
    passages = '\n'.join(c['path']+'\n'+c['body'] for c in selected)
    if mode == 'free':
        instruction = FREE
    else:
        candidates = '\n'.join(f"{c['id']}: {c['text']}" for c in fixture['choices'])
        instruction = (CHOICE+'\n\nText to replace in '+fixture['source_path']+':\n'+fixture['old']+
                       '\n\nChoices:\n'+candidates)
    return instruction+'\n\nIssue:\n'+fixture['issue']+'\nRetrieved snippets:\n'+passages


def capture(model_key, model, tokenizer, fixture_file, mode, outdir):
    raw_fixture = fixture_file.read_bytes()
    f = json.loads(raw_fixture)
    ids = [c['id'] for c in f['chunks']]
    options = [c['id'] for c in f['choices']]
    if ids != ['A', 'B', 'C'] or len(set(options)) != len(options) or '0' not in options:
        raise ValueError('Case must have ordered A/B/C chunks and unique choices including 0')
    case = f['case']
    if not re.fullmatch(r'[A-Za-z0-9_-]+', case):
        raise ValueError('Invalid case ID')
    path = outdir / f'{mode}-{model_key}-{case}.jsonl'
    if path.exists():
        raise FileExistsError(path)
    partial = path.with_suffix('.partial')
    base, revision = MODELS[model_key]
    limit = TOKEN_LIMIT[mode]
    with partial.open('x') as stream:
        for repeat in (1, 2):
            for n in range(4):
                for subset in combinations(f['chunks'], n):
                    text = user_prompt(f, mode, subset)
                    prompt = tokenizer.apply_chat_template([dict(role='user', content=text)],
                                                           tokenize=False, add_generation_prompt=True)
                    mx.clear_cache()
                    mx.reset_peak_memory()
                    start = perf_counter()
                    raw = generate(model, tokenizer, prompt=prompt, max_tokens=limit,
                                   sampler=make_sampler(temp=0), verbose=False)
                    elapsed = perf_counter() - start
                    pick = raw.strip() if mode == 'choice' and raw.strip() in options else None
                    row = dict(case=case, mode=mode, model_key=model_key, model=base, revision=revision,
                               versions=VERSIONS, fixture_sha256=sha256(raw_fixture).hexdigest(),
                               prompt_sha256=sha256(prompt.encode()).hexdigest(),
                               user_text_sha256=sha256(text.encode()).hexdigest(),
                               ids=[c['id'] for c in subset], repeat=repeat, answer=raw,
                               choice=pick, seconds=elapsed, peak_mlx_gib=mx.get_peak_memory()/2**30,
                               max_tokens=limit, temperature=0)
                    stream.write(json.dumps(row, ensure_ascii=False)+'\n')
                    stream.flush()
    partial.rename(path)
    print(path.name, flush=True)


def load_cached(model_key):
    hub = Path(os.environ.get('HF_HUB_CACHE', Path.home()/'.cache/huggingface/hub'))
    base, rev = MODELS[model_key]
    snapshot = hub / ('models--' + base.replace('/', '--')) / 'snapshots' / rev
    if not snapshot.is_dir():
        raise FileNotFoundError(f'Local cached snapshot required: {base}@{rev}')
    return load(str(snapshot))


def cached_writer(model_key):
    model, tokenizer = load_cached(model_key)

    def ask(question, limit):
        prompt = tokenizer.apply_chat_template([dict(role='user', content=question)],
                                               tokenize=False, add_generation_prompt=True)
        mx.clear_cache()
        return generate(model, tokenizer, prompt=prompt, max_tokens=limit,
                        sampler=make_sampler(temp=0), verbose=False)
    return ask


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--cases', type=Path, nargs='+', help='Defaults to cases/*.json alongside this script')
    parser.add_argument('--models', nargs='+', choices=MODELS, default=list(MODELS))
    parser.add_argument('--modes', nargs='+', choices=TOKEN_LIMIT, default=['free', 'choice'])
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    files = args.cases or sorted((Path(__file__).parent/'cases').glob('*.json'))
    if not files:
        parser.error('No case fixtures supplied')
    args.output_dir.mkdir(exist_ok=True, parents=True)
    for model_key in args.models:
        try:
            model, tok = load_cached(model_key)
        except FileNotFoundError as exc:
            parser.error(str(exc))
        warm = tok.apply_chat_template([dict(role='user', content='Reply OK.')],
                                       tokenize=False, add_generation_prompt=True)
        generate(model, tok, prompt=warm, max_tokens=4, sampler=make_sampler(temp=0))
        for f in files:
            for mode in args.modes:
                capture(model_key, model, tok, f, mode, args.output_dir)
        del model, tok
        mx.clear_cache()


if __name__ == '__main__':
    main()
