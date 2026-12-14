"""Read-only access to the files the API serves.

Per dataset it reads five things and nothing else:
  datasets/<dataset>/frozen/companies.json   the companies in the corpus
  data/<dataset>/corpus.jsonl                the passages (contracts/README.md section 1)
  data/<dataset>/questions.jsonl             question ids and text, when it has been exported (proposed)
  results/<dataset>/*.json                   saved scorer output
  results/<dataset>/<arm>/answers.jsonl      saved answer records (contracts/README.md section 4)

It never opens the gold passages, the reference answers or the benchmark source file. Paths are built
from a fixed list of dataset names and from names found on disk, never from request text.
"""
import json, re
from pathlib import Path

DATASETS = ("finmultihopqa", "finrate")
ARM_NAME = re.compile(r"[a-z0-9_]{1,64}")


class ApiError(Exception):
    """An error the API reports to the caller as {"error": {"code": ..., "message": ...}}."""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def json_lines(text):
    """The non-blank lines of a JSON Lines file. Split on the newline only: str.splitlines() also breaks
    on U+2028, U+2029, U+0085 and form feed, which a writer using ensure_ascii=False leaves inside strings."""
    return [line for line in text.split("\n") if line.strip()]


def nulls_last(values):
    """A sort key for a tuple of fields any of which may be null: nulls sort after everything else, and a
    null is never compared with a value, so sorting cannot raise TypeError."""
    return tuple((value is None, 0 if value is None else value) for value in values)


def filing_reference(passage):
    """Where a passage comes from in the original filing. A FinMultiHopQA passage id is
    <source_file>|<page_id>|<chunk_id>; for any other id form those three fields are null."""
    ref = {k: passage.get(k) for k in ("company", "fiscal_year", "filing_type", "filing_date", "section", "source_url")}
    parts = str(passage.get("passage_id")).split("|")
    known = len(parts) == 3 and parts[0].endswith(".pdf")
    ref.update(dict(zip(("source_file", "page", "chunk"), parts if known else (None, None, None))))
    return ref


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self._cache = {}

    def _read(self, path, parse):
        """parse(text) of a file, or None if it is absent. Re-read only when the file changes."""
        try:
            stat = path.stat()
        except OSError:
            return None
        stamp = (stat.st_mtime_ns, stat.st_size)
        if self._cache.get(path, (None,))[0] != stamp:
            self._cache[path] = (stamp, parse(path.read_text()))
        return self._cache[path][1]

    def check_dataset(self, dataset):
        if dataset not in DATASETS:
            raise ApiError(404, "unknown_dataset", f"unknown dataset {dataset!r}; known datasets: {', '.join(DATASETS)}")

    # ---- corpus ----

    def corpus(self, dataset):
        """{passage_id: passage} in id order, or None when the corpus has not been built."""
        def parse(text):
            passages = (json.loads(line) for line in json_lines(text))
            return {p["passage_id"]: p for p in sorted((p for p in passages if p.get("dataset") == dataset),
                                                       key=lambda p: p["passage_id"])}
        return self._read(self.root / "data" / dataset / "corpus.jsonl", parse)

    def require_corpus(self, dataset):
        corpus = self.corpus(dataset)
        if corpus is None:
            raise ApiError(503, "corpus_unavailable",
                           f"no corpus on disk for {dataset}: build data/{dataset}/corpus.jsonl first (see README.md)")
        return corpus

    def passage(self, dataset, passage_id):
        passage = self.require_corpus(dataset).get(passage_id)
        if passage is None:
            raise ApiError(404, "unknown_passage", f"no passage {passage_id!r} in the {dataset} corpus")
        return passage

    def companies(self, dataset):
        """The companies of a dataset with their filings. Counts come from the corpus when it is on disk."""
        listed = self._read(self.root / "datasets" / dataset / "frozen" / "companies.json", json.loads)
        return self.company_index(dataset, listed)

    def company_index(self, dataset, listed=None):
        corpus = self.corpus(dataset)
        if listed is None and corpus is None:
            raise ApiError(503, "dataset_unavailable", f"nothing on disk for {dataset} yet: no company list and no corpus")
        filings = {}
        for p in (corpus or {}).values():
            key = (p.get("company"), p.get("fiscal_year"), p.get("filing_type"), p.get("filing_date"))
            filings[key] = filings.get(key, 0) + 1
        companies = []
        for company in sorted(listed if listed is not None else {k[0] for k in filings}, key=lambda c: nulls_last([c])):
            own = sorted(((k, n) for k, n in filings.items() if k[0] == company), key=lambda item: nulls_last(item[0]))
            companies.append({"company": company,
                              "fiscal_years": sorted({k[1] for k, _ in own}, key=lambda year: nulls_last([year])),
                              "passages": sum(n for _, n in own) if corpus is not None else None,
                              "filings": [{"fiscal_year": k[1], "filing_type": k[2], "filing_date": k[3], "passages": n}
                                          for k, n in own]})
        return {"corpus_available": corpus is not None, "companies": companies}

    def questions(self, dataset):
        """{question_id: question text}, or None when the questions file has not been exported.
        Only the two named fields are taken from each line; anything else in the file is ignored."""
        def parse(text):
            found = {}
            for line in json_lines(text):
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict) and isinstance(record.get("question_id"), str) and isinstance(record.get("question"), str):
                    found[record["question_id"]] = record["question"]
            return found
        return self._read(self.root / "data" / dataset / "questions.jsonl", parse)

    # ---- saved results ----

    def benchmarks(self, dataset):
        """{name: scorer output} for every results/<dataset>/*.json that is scorer output for this dataset.
        The local path of each answers file is dropped."""
        def parse(text):
            try:
                result = json.loads(text)
            except ValueError:
                return None
            if not isinstance(result, dict) or result.get("dataset") != dataset or not isinstance(result.get("arms"), dict):
                return None
            return {**result, "arms": {arm: {k: v for k, v in summary.items() if k != "answers"}
                                       for arm, summary in result["arms"].items() if isinstance(summary, dict)}}
        found = {}
        for path in sorted((self.root / "results" / dataset).glob("*.json")):
            result = self._read(path, parse)
            if result is not None:
                found[path.stem] = result
        return found

    def arms(self, dataset):
        """Names of the arms that have saved answers for this dataset."""
        return sorted(p.parent.name for p in (self.root / "results" / dataset).glob("*/answers.jsonl")
                      if ARM_NAME.fullmatch(p.parent.name))

    def answers(self, dataset, arm):
        """{question_id: answer record} for one arm. Lines that are not records of this dataset are skipped."""
        def parse(text):
            records = {}
            for line in json_lines(text):
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict) and record.get("dataset") == dataset and isinstance(record.get("question_id"), str):
                    records[record["question_id"]] = record
            return records
        if arm not in self.arms(dataset):
            raise ApiError(404, "unknown_arm", f"no saved answers for arm {arm!r} in {dataset}")
        return self._read(self.root / "results" / dataset / arm / "answers.jsonl", parse) or {}
