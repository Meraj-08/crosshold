# Go-to-market

Crosshold answers two questions about a watchlist of companies, from their SEC filings, with the passage attached:

1. Which other names on my list have a disclosed financial link to this company?
2. When this company changed how it reports, what did the old filing say, and what was public on a given date?

This page covers who it is for, what it replaces, what we measured, and what we have not proven yet. Every number is either measured on the frozen benchmark run, cited, or labelled as an estimate or a hypothesis.

Live demo: https://crosshold.vercel.app/

## Who it is for

**Persona (a composite, not a customer): Maya, a buy-side or credit analyst covering 15–40 names across sectors.**

- Her book mixes integrated oil, utilities, autos and media, so the links that matter cross industries.
- Before a model update or an investment committee she needs the disclosed link or the old-period number, with the filing, page and date she can cite.
- She already pays for a terminal and probably a document-search seat. She does not want another general search tool.

Also a fit: credit analysts tracking counterparty and contract exposure, and the associates who prepare their packs.

## The job and the pain

| Pain | Evidence |
| --- | --- |
| **10-Ks are long and getting harder to read.** Cross-checking several issuers over several years is slow. | The median 10-K more than doubled, from about 23,000 words in 1996 to over 49,000 in 2013, while readability and specificity fell ([Dyer, Lang & Stice-Lawrence, *J. Accounting & Economics* 2017](https://ideas.repec.org/a/eee/jaecon/v64y2017i2p221-245.html); word counts from the [authors' summary](https://clsbluesky.law.columbia.edu/2016/05/05/the-ever-expanding-10-k-why-are-10-ks-getting-so-much-longer-and-does-it-matter/)). |
| **Cross-company dependencies get missed, and the misses are priced.** | Investors underreact to disclosed customer–supplier links: a strategy buying suppliers after good customer news earned about 1.55% a month. 78% of those links cross industries ([Cohen & Frazzini, *J. Finance* 2008](https://ideas.repec.org/a/bla/jfinan/v63y2008i4p1977-2011.html)). |
| **Segments get redrawn, and later filings recast the old years.** The number you remember is no longer the number in the latest 10-K. | When reportable segments change, prior periods must be recast unless impracticable (ASC 280-10-50-34; [Deloitte segment roadmap §4.9](https://dart.deloitte.com/USDART/home/codification/presentation/asc280-10/roadmap-segment-reporting/chapter-4-disclosure-requirements/4-9-restatement-segment-data-because)). |
| **Standard RAG breaks on exactly these questions.** | A shared vector store answered 19% of FinanceBench correctly ([Islam et al. 2023](https://arxiv.org/abs/2311.11944)). On Fin-RATE's cross-company questions, flat retrievers reach 5.9–9.7% Recall@10 ([Jiang et al. 2026](https://arxiv.org/abs/2602.07294)). FinMultiHopQA's authors find structure matters most on cross-company and cross-year questions ([Arun et al. 2025](https://arxiv.org/abs/2510.02906)). |

## The workflow in Crosshold

**Watchlist → evidence passage → disclosure history.** Three views in the [live demo](https://crosshold.vercel.app/).

### 1. Watchlist: cross-company links

Ask what connects a company to the rest of the list. Each link opens the filing passage it came from. Three links verified in the corpus, all touching Chevron:

| Link | Type | What the filing says |
| --- | --- | --- |
| Southern Company → Chevron | Customer contract | "Mississippi Power and its largest retail customer, Chevron Products Company (Chevron), have agreements under which Mississippi Power provides retail service to the Chevron refinery in Pascagoula, Mississippi through at least 2038." Southern 10-K, year ended 2023-12-31, filed 2024-02-15 (`SO_10k_2023.pdf\|page_115\|chunk_3`) |
| ConocoPhillips ↔ Chevron | Joint venture | ConocoPhillips owns 52.2% of Alba Plant LLC, "our joint venture with Chevron Corporation (27.8 percent)". ConocoPhillips FY2024 10-K, filed 2025-02-18 (`COP_10k_2024.pdf\|page_12\|chunk_5`) |
| Exxon Mobil → Chevron | Contract right over a deal | An arbitration over Exxon's right of first refusal in Guyana's Stabroek Block "has delayed completion" of Chevron's Hess acquisition; a decision for Exxon "would cause the transaction not to be completed." Chevron FY2024 10-K, filed 2025-02-21 (`CVX_10k_2024.pdf\|page_104\|chunk_3`) |

None of these share a keyword with a sector screen. That is the point: they are contracts and stakes, not themes. The Hess outcome after that filing is outside the corpus and is not claimed.

### 2. History: what was public, and when

Pick a company, a topic and a "public as of" date. Crosshold lays out the filings by fiscal period and marks which were public on that date.

**Disney's segments, as the filings show them:**

| Filed | Filing | What it reports |
| --- | --- | --- |
| 2022-11-29 | Fiscal 2022 10-K | Two segments: Disney Media and Entertainment Distribution, and Disney Parks, Experiences and Products (`DIS_10k_2022.pdf\|page_5\|chunk_1`) |
| 2023-11-21 | Fiscal 2023 10-K | First 10-K whose EDGAR text contains "three segments: Entertainment" (EDGAR full-text index; outside the benchmark slice) |
| 2024-11-14 | Fiscal 2024 10-K | Three segments: Entertainment, Sports and Experiences. "In fiscal 2023, we reorganized our media and entertainment operations … into two segments" (`DIS_10k_2024.pdf\|page_22\|chunk_1`). Fiscal 2022 is reprinted on the new grid (`page_93\|chunk_2`) |

An analyst comparing fiscal 2022 numbers needs to know which of these filings she is reading. Two traps show up in this benchmark's own files. `DIS_10k_2023.pdf` and `DIS_10k_2024.pdf` are both the fiscal 2024 10-K. Several files named `*_2022.pdf` are the year ended 2021. Crosshold shows the filing date next to every passage for this reason.

### 3. Benchmarks: every system, every question

The same questions, scored for every retrieval arm, with the cited passages. Judges can check any number below themselves.

## Why the alternatives fall short

These are product readings, not measurements. Each tool is good at its own job.

| Alternative | What it does well | What it does not do for this job |
| --- | --- | --- |
| **Terminals** (Bloomberg, Capital IQ) | Prices, messaging, normalized fundamentals, comps | No saved graph of contract and venture links between the names on your list. Recast segment history is a number, not the filing trail behind it. |
| **AI document search** (AlphaSense-style) | Broad search over filings, broker research and transcripts; finds a passage fast | Answers a query, not a watchlist. No persistent cross-company link graph, and no built-in check that a passage is from the period you meant. |
| **Generic RAG over EDGAR** | Cheap, quotes a page | Mixes companies and years. On this benchmark plain vector RAG recovered every required passage for 22% of questions (below). |

Crosshold does not replace a terminal or a research library. It sits next to them as the filings-evidence layer for a named watchlist.

## Measured evidence

FinMultiHopQA, official test split, frozen at tag [`freeze-fmqa-v2`](https://github.com/Meraj-08/crosshold/tree/freeze-fmqa-v2). Full tables and intervals: [`results/finmultihopqa/README.md`](../results/finmultihopqa/README.md).

| Measure | Plain vector RAG | Crosshold `hybrid` | Change | Questions |
| --- | ---: | ---: | ---: | ---: |
| Recall@10 | 0.430 | 0.584 | **+36%** (+0.155, 95% CI +0.140 to +0.169) | 1,948 |
| Complete evidence chain in top 10 | 0.221 | 0.338 | **+53%** (+0.117, CI +0.099 to +0.135) | 1,948 |
| Fully correct answers (10/10) | 8.6% | 14.4% | **1.7×** (+5.8 pts, CI +2.8 to +8.9) | 360 |

**Stated plainly:**

- A strong filtered baseline (`vector_filtered`: company and year scoping, dense + keyword search, reranker) **ties** Crosshold on recall, complete chains and answers, and ranks the first relevant passage slightly higher (MRR 0.578 vs 0.550).
- Most of the gain over plain RAG comes from **scoping by company and year**. The graph walk added no measurable retrieval benefit (`hybrid` vs `hybrid_no_walk`: tie).
- The graph's value to the analyst is the inspectable path between companies and the dated disclosure history above. That is a product claim, not a benchmark result.
- No return on investment is claimed. Time saved has not been measured; the pilot below is designed to measure it, starting with an informal ~10-minute baseline protocol in [docs/time-test.md](time-test.md).

## Buyer evidence

**Status:** Collecting — 0 responses as of 2026-12-15 02:05 IST.

**How we asked:** Prospective analysts were sent the [live demo](https://crosshold.vercel.app/) along with two short questions. Quotes below will be used with permission and attributed by **role only** (for example, `credit analyst, mid-size bank`).

**Outreach message sent:**

> Quick favour, 2 min. This is Crosshold, an analyst tool that links companies' SEC filings and shows the evidence: https://crosshold.vercel.app/ — (1) Would this save you time in your work? On what task? (2) What would you pay or need before using it?

| Role | The task they'd use it for | Quote | What they'd need first |
| --- | --- | --- | --- |
| | | | |

## Pricing hypothesis

**Hypothesis to test, not a price list and not a willingness-to-pay finding.**

| Offer | Hypothesis |
| --- | --- |
| Analyst seat, filings-only watchlist | ~$8,000 per analyst per year |
| Team, up to 5 seats | ~$25,000 per year |
| Add-on for teams that already pay for document search | ~$2,000–4,000 per seat per year, links and history only |

Comparables, from third-party reports rather than vendor list prices:

| Product | Reported price | Source |
| --- | --- | --- |
| Bloomberg Terminal | ~$31,980 per single seat per year (~$28,320 multi-seat) | [Maxi Capitalist, 2026](https://maxicapitalist.com/library/bloomberg-terminal-ai-era/), citing a client letter |
| AlphaSense | Median ~$17,500–18,750 per year; range ~$9,250–51,000 | [Coruzant, 2026](https://coruzant.com/ai/alphasense-review/) and [Market Intelligence Tools, 2026](https://marketintelligencetools.com/reports/expert-network-cost/), citing Vendr buyer data |
| Tegus (now AlphaSense) | Median ~$30,000 per year | [Market Intelligence Tools, 2026](https://marketintelligencetools.com/reports/expert-network-cost/) |

Why this band: it sits under the document-search contracts and far under a terminal seat. As built, the product does neither job, so it has to price as a complement.

## Honest limits

- **Filings only.** 10-K passages from a benchmark slice: 8 companies, 24 filings, 2,143 passages. No 10-Qs, 8-Ks, transcripts, prices or broker research yet. A link absent from the slice may still be in the full filing.
- **Benchmark license.** FinMultiHopQA is [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). The demo corpus is for evaluation, not commercial use. A product needs its own EDGAR ingest.
- **Unofficial judge.** Answer accuracy was graded by an alternate model judge with one prompt for every arm, not the benchmark's own judge ensemble. Comparisons between arms are sounder than the absolute percentages.
- **The graph walk is not yet a retrieval win.** It ties the walk-free variant on the benchmark.
- **No customers yet.** The persona and pricing come from desk research, not interviews.

## Next steps

### Pilot plan (4 weeks, 2–3 analysts)

1. **Week 0.** Load the analyst's own watchlist from EDGAR, 10-K plus 10-Q.
2. **Weeks 1–3.** Shadow two recurring tasks: the pre-meeting link check and a segment or period rebuild. Log time, sources opened and errors caught, with and without Crosshold.
3. **Week 4.** Report measured time per task, links found that the analyst did not know, and wrong-period citations avoided. Then decide on price, with the figures from the pilot rather than estimates.

### Five buyer-interview questions

1. Tell me about the last time you needed a link between two companies that was a contract, a venture or a customer, not a sector theme. Where did you look first, and what did you almost cite by mistake?
2. When a company you cover changes segments, how do you rebuild the old year? Do you trust the original 10-K or the later one that recasts it?
3. Of your terminal, document-search tool, expert calls and internal EDGAR search, which would you drop if this worked, and which would you keep next to it?
4. What would make you refuse a tool that only covers your names and only reads filings, even if these examples were right?
5. Who else has to say yes, and what would a pilot need to show them: time saved, a trail back to the filing page, or a bad passage the tool refused?
