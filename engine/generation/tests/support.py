"""A small made-up data root and model doubles for the generation tests. Nothing here touches the network.

The root has six passages, five questions (three tuning, two reported) and, in the places the real
repository keeps them, a gold file and a reference-answer file holding a secret that no test run may
open or reproduce.
"""
import asyncio, json, stat, sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

from engine.generation.context import Answer, estimate_tokens
from engine.generation.generate import _Offline

FM = "finmultihopqa"
SECRET = "SECRET_GOLD"
PRICED_MODEL = "claude-haiku-5-5"   # a real model id with a list price; only ever paired with a fake transport here
DEV = ["qualitative_2hop_cross_company-00001", "qualitative_2hop_intra_doc-00002", "quantitative_3hop_cross_year_type1-00003"]
REPORTED = ["quantitative_2hop_cross_company-00004", "quantitative_3hop_intra_doc_type2-00005"]
QUESTIONS = {DEV[0]: "What links Disney parks and General Motors ventures?", DEV[1]: "What does GM say about joint ventures?",
             DEV[2]: "How did Disney segments revenue change?", REPORTED[0]: "Compare Disney and GM revenue.",
             REPORTED[1]: "What are the Southern Company regulated utilities?"}


def passage(passage_id, company, year, text):
    return {"passage_id": passage_id, "dataset": FM, "company": company, "fiscal_year": year, "filing_type": "10-K",
            "filing_date": None, "section": None, "text": text, "source_url": None}

PASSAGES = [passage("DIS_10k_2022.pdf|page_3|chunk_1", "DIS", 2022, "Disney segments revenue in 2022 was reported by segment."),
            passage("DIS_10k_2023.pdf|page_4|chunk_1", "DIS", 2023, "Disney segments revenue in 2023 rose. " + "Parks detail. " * 60),
            passage("DIS_10k_2023.pdf|page_4|chunk_2", "DIS", 2023, "Disney parks attendance and ventures."),
            passage("GM_10k_2023.pdf|page_9|chunk_1", "GM", 2023, "General Motors joint ventures in China."),
            passage("GM_10k_2024.pdf|page_9|chunk_1", "GM", 2024, "General Motors revenue and joint ventures in 2024."),
            passage("SO_10k_2024.pdf|page_2|chunk_1", "SO", 2024, "Southern Company regulated utilities serve customers.")]
CORPUS = {p["passage_id"]: p for p in PASSAGES}
IDS = [p["passage_id"] for p in PASSAGES]


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content))

def jsonl(records):
    return "".join(json.dumps(r) + "\n" for r in records)

def build_root(root):
    frozen = root / "datasets" / FM / "frozen"
    write(frozen / "dev_ids.json", DEV)
    write(frozen / "retrieval_ids.json", REPORTED)
    write(frozen / "test_ids.json", REPORTED[:1])
    write(frozen / "companies.json", ["DIS", "GM", "SO"])
    write(frozen / "gold_passages.json", {q: [IDS[i % len(IDS)], f"{SECRET}|page_1|chunk_1"] for i, q in enumerate(DEV + REPORTED)})
    write(root / "data" / FM / "corpus.jsonl", jsonl(PASSAGES))
    write(root / "data" / FM / "questions.jsonl", jsonl({"question_id": q, "question": t} for q, t in QUESTIONS.items()))
    write(root / "data" / FM / "reference_answers.jsonl", jsonl([{"question_id": DEV[0], "answer": SECRET}]))
    return root


def retrieval(ids=None, **extra):
    """A retrieval result in the contract's section 3 shape."""
    ids = IDS if ids is None else ids
    return {"passage_ids": list(ids), "passages": [CORPUS[i]["text"] for i in ids if i in CORPUS], "graph_paths": [],
            "retrieval_ms": 7, "tokens": 0, **extra}


class Transport:
    """Stands where the Anthropic SDK's messages.parse would be. Counts calls and replies as told."""

    def __init__(self, citations=("P1",), answer="A made-up answer.", fail_on=None, input_tokens=None, output_tokens=40):
        self.citations, self.answer, self.fail_on = list(citations), answer, fail_on
        self.input_tokens, self.output_tokens, self.calls = input_tokens, output_tokens, []

    async def __call__(self, *, system, messages, **request):
        user = messages[0]["content"]
        self.calls.append(user)
        await asyncio.sleep(0)   # give way like a network call does, so calls made together overlap
        if self.fail_on and self.fail_on in user:
            raise RuntimeError("Answer: reply cut off at max_tokens")
        reply = Answer(answer=self.answer, explanation="A made-up explanation.", citations=self.citations)
        usage = SimpleNamespace(input_tokens=self.input_tokens or estimate_tokens(system + user), output_tokens=self.output_tokens)
        return SimpleNamespace(stop_reason="end_turn", stop_details=None, parsed_output=reply, usage=usage)


def fake_client(cache_dir, transport=None, model=PRICED_MODEL, **options):
    """An llm.py client for `model` whose calls go to a Transport instead of the network."""
    return _Offline(model, cache_dir, transport or Transport(), **options)


def register_retrieve(name, function):
    """Make `function` importable as 'crosshold_test_retrievers:<name>' for the runner's --retrieve."""
    module = sys.modules.setdefault("crosshold_test_retrievers", ModuleType("crosshold_test_retrievers"))
    setattr(module, name, function)
    return f"crosshold_test_retrievers:{name}"


class CountingRetrieve:
    """A real-looking (not stand-in) retrieve function: all passages, in corpus order, cut to top_k."""

    def __init__(self, graph_paths=None):
        self.calls, self.graph_paths = [], graph_paths or []

    def __call__(self, question, dataset, top_k, token_budget):
        self.calls.append(question)
        return retrieval(IDS[:top_k], graph_paths=self.graph_paths)


opened = []
sys.addaudithook(lambda event, args: opened.append(str(args[0])) if event == "open" else None)

def forbidden_opens(since=0):
    """Paths opened since position `since` in the log that the generator must never read."""
    return [p for p in opened[since:] if "gold_passages" in p or "reference_answers" in p or p.endswith(".parquet")]


def fake_claude(directory, fail_on=None, error="API Error: 429 rate_limit_error: Rate limited", input_tokens=2500):
    """A `claude` executable for CROSSHOLD_CLAUDE_BIN: it logs each call (argv, stdin, environment) to calls.jsonl and
    answers like `claude -p --output-format json`, citing P1. A prompt containing `fail_on` gets an error result
    with `error` as its text. Edit config.json beside it to change either between calls."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "config.json").write_text(json.dumps({"fail_on": fail_on, "error": error, "input_tokens": input_tokens}))
    script = directory / "claude"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        f"here = {str(directory)!r}\n"
        "config = json.load(open(os.path.join(here, 'config.json')))\n"
        "stdin = sys.stdin.read()\n"
        "open(os.path.join(here, 'calls.jsonl'), 'a').write(json.dumps({'argv': sys.argv[1:], 'stdin': stdin, 'env': dict(os.environ)}) + '\\n')\n"
        "if config['fail_on'] and config['fail_on'] in stdin:\n"
        "    print(json.dumps({'type': 'result', 'is_error': True, 'subtype': 'error_during_execution', 'result': config['error']}))\n"
        "    sys.exit(1)\n"
        "reply = {'answer': 'A made-up answer.', 'explanation': 'A made-up explanation.', 'citations': ['P1']}\n"
        "print(json.dumps({'type': 'result', 'is_error': False, 'stop_reason': 'end_turn', 'result': '', 'structured_output': reply,\n"
        "                  'usage': {'input_tokens': config['input_tokens'], 'output_tokens': 60}}))\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def claude_calls(directory):
    path = Path(directory) / "calls.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
