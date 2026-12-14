"""The answer prompt and the context builder. Both are the same for every arm.

Everything that decides what the answer model reads is in this file, and prompt_checksum() covers
all of it, so a run manifest can show that two arms were asked in exactly the same way.

The context is built from the ranked passage ids of a retrieval result and from the corpus. Passage
text and the header line come from the corpus, never from what an arm returned, so every arm's
model reads identical text for the same passage. Graph paths are not shown to the model.
"""
import hashlib, json, math, re

from pydantic import BaseModel, Field

SYSTEM_PROMPT = """\
You answer questions about companies' annual reports (SEC Form 10-K filings) for a financial analyst.

You are given a numbered list of passages retrieved from those filings, then a question. Each passage \
starts with a header naming the company, the fiscal year label and the form. The passages are all you \
know about the filings. Answer from them alone and not from memory, because the analyst will check \
every claim against the passages you cite.

- Give the answer the question asks for, directly. For a figure, state the number with its unit and \
period as the passage gives it. If you calculate, use figures from the passages and show the arithmetic \
in the explanation.
- When a question spans companies or years, take each part from a passage of that company and year. \
Check the header before using a figure.
- If the passages do not contain what is needed, say which part is missing instead of guessing, and \
answer the parts you can.
- Cite the passages your answer relies on by their labels, such as P1. Cite only passages you used; do \
not cite a passage merely because it is on the topic."""

USER_TEMPLATE = "<passages>\n{passages}\n</passages>\n\nQuestion: {question}"
PASSAGE_SEPARATOR = "\n\n"
RANK_PREFIX = "[P{rank}] "
PASSAGE_TEMPLATE = RANK_PREFIX + "{header}\n{text}"
HEADER_TEMPLATE = "[Company: {company} | Fiscal year: FY{fiscal_year} | Form {filing_type}]"  # contracts/README.md section 1
NO_PASSAGES = "(no passages were retrieved)"
DEFAULT_CONTEXT_BUDGET = 6000  # provisional passage budget
CHARS_PER_TOKEN = 4          # the offline token estimate: one token per four characters, rounded up, each whitespace run one character
MIN_TRUNCATED_TOKENS = 100   # a cut passage shorter than this is dropped instead of shown
CUT_MARKER = "\n[passage cut here to fit the context budget]"
CONTEXT_RULE = ("ranked order with separators charged to following passage; whole passages while they fit; cut the first that does not fit; stop; "
                "tokens estimated on the text with each whitespace run counted as one character")


class Answer(BaseModel):
    """What the answer model returns."""
    answer: str = Field(description="The answer to the question, in one to three sentences.")
    explanation: str = Field(description="How the cited passages support the answer, with any arithmetic shown.")
    citations: list[str] = Field(description="Labels of the passages the answer relies on, for example ['P1', 'P3'].")


_WHITESPACE = re.compile(r"\s+")


def estimate_tokens(text):
    """Tokens in `text`, estimated offline: one per CHARS_PER_TOKEN characters, rounded up, with each run of
    whitespace counted as one character. The text itself is sent unedited (table padding kept); a tokenizer
    encodes a run of spaces in far fewer tokens than characters / 4, so counting raw padding charged a padded
    table up to 16 times its cost and the budget dropped passages that fit. This is the one estimator for every
    arm's budget (engine/hybrid/budget.py) and for build_context. Real counts need the model's tokenizer, which
    needs the network; the true number of input tokens is recorded for every question once the model has answered."""
    return math.ceil(len(_WHITESPACE.sub(" ", text)) / CHARS_PER_TOKEN)


def header(passage):
    """The passage header. An unknown fiscal year (SUPPLEMENTARY Fin-RATE) is omitted, never shown as FYNone.
    Passages with a year render exactly as HEADER_TEMPLATE, so existing prompts are unchanged."""
    if passage["fiscal_year"] is None:
        return HEADER_TEMPLATE.replace(" | Fiscal year: FY{fiscal_year}", "").format(
            company=passage["company"], filing_type=passage["filing_type"])
    return HEADER_TEMPLATE.format(company=passage["company"], fiscal_year=passage["fiscal_year"],
                                  filing_type=passage["filing_type"])


def passage_text(passage):
    return f"{header(passage)}\n{passage['text'].strip()}"


def ranked_text(rank, text):
    return (PASSAGE_SEPARATOR if rank > 1 else "") + RANK_PREFIX.format(rank=rank) + text


def resolve_passages(retrieval, corpus=None):
    """The ranked passages of a retrieval result as passage objects (contracts/README.md section 1).
    With a corpus ({passage_id: passage}), every id is looked up there. Without one, the retrieval
    result must carry passage objects, because the header needs company, year and form."""
    ids = retrieval["passage_ids"]
    if corpus is not None:
        missing = [i for i in ids if i not in corpus]
        if missing:
            raise KeyError(f"retrieved passage {missing[0]!r} is not in the corpus ({len(missing)} unknown ids)")
        return [corpus[i] for i in ids]
    given = retrieval.get("passages") or []
    if len(given) != len(ids) or not all(isinstance(p, dict) and p.get("passage_id") == i for p, i in zip(given, ids)):
        raise ValueError("without a corpus, `passages` must hold one passage object per passage id, in the same order")
    return given


def build_context(question, passages, budget, count=estimate_tokens):
    """The user message for one question, and the passage ids shown in it, as {label: passage_id}.

    Rule, the same for every arm. Passages are taken in ranked order. Each is rendered as a label,
    the header line and the unedited text, and costs count(rendered) tokens. A passage is included
    whole while the running total stays within `budget`. The first passage that does not fit is cut
    at the end to the tokens that remain and marked as cut, unless fewer than MIN_TRUNCATED_TOKENS
    remain, in which case it is left out. Nothing after that passage is included, even if it would
    fit. A repeated passage id is shown once, at its first rank. The budget covers the passages;
    the system prompt and the question are outside it.
    """
    shown, blocks, used, seen = {}, [], 0, set()
    for passage in passages:
        if passage["passage_id"] in seen:
            continue
        seen.add(passage["passage_id"])
        rank = len(shown) + 1
        block = ranked_text(rank, passage_text(passage))
        cost = count(block)
        if used + cost > budget:
            room = budget - used - count(CUT_MARKER)
            if room < MIN_TRUNCATED_TOKENS:
                break
            low, high = 0, len(block)          # the longest prefix that fits, found by bisection
            while low < high:
                middle = (low + high + 1) // 2
                low, high = (middle, high) if count(block[:middle]) <= room else (low, middle - 1)
            blocks.append(block[:low].rstrip() + CUT_MARKER)
            shown[f"P{rank}"] = passage["passage_id"]
            break
        blocks.append(block)
        shown[f"P{rank}"] = passage["passage_id"]
        used += cost
    text = USER_TEMPLATE.format(passages="".join(blocks) if blocks else NO_PASSAGES, question=question.strip())
    return text, shown


def prompt_parts():
    """Everything prompt_checksum() covers, by name, so a run manifest can carry the prompt in full."""
    return {"system": SYSTEM_PROMPT, "user_template": USER_TEMPLATE, "passage_separator": PASSAGE_SEPARATOR,
            "passage_template": PASSAGE_TEMPLATE, "header_template": HEADER_TEMPLATE, "no_passages": NO_PASSAGES,
            "cut_marker": CUT_MARKER, "chars_per_token": CHARS_PER_TOKEN, "min_truncated_tokens": MIN_TRUNCATED_TOKENS,
            "context_rule": CONTEXT_RULE, "reply_schema": Answer.model_json_schema()}


def prompt_checksum():
    """sha256 over everything in this file that decides what the model is asked."""
    parts = [SYSTEM_PROMPT, USER_TEMPLATE, PASSAGE_SEPARATOR, PASSAGE_TEMPLATE, HEADER_TEMPLATE, NO_PASSAGES, CUT_MARKER, CHARS_PER_TOKEN,
             MIN_TRUNCATED_TOKENS, CONTEXT_RULE, Answer.model_json_schema()]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()
