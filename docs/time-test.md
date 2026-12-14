# Informal time-test protocol

A quick (~10-minute) side-by-side timing check comparing **Crosshold** ([live demo](https://crosshold.vercel.app/)) against **manual SEC EDGAR search plus reading the 10-K**, designed as an early speed check ahead of the 4-week analyst pilot in [docs/GTM.md](GTM.md).

**Status:** Not yet run — protocol ready for Meraj's timing session.

> **Honest caveat — informal sanity check, not a study**
>
> - **`n = 1` tester:** Run by the author (Meraj).
> - **Prior-knowledge / learning bias:** Because the tester built the demo and already knows the answers, companies, and target filings, both runs will be faster than a cold analyst's search — especially manual EDGAR queries, where knowing which keywords and fiscal years to search removes normal trial-and-error.
> - **What randomization mitigates:** Randomizing the task sequence (1–3) and coin-flipping which arm runs first for each task (`WITH Crosshold` vs. `WITHOUT Crosshold`) mitigates **within-session order and carryover bias** — specifically, seeing the exact filing date, entity name, or phrase in the first arm and carrying it straight into the second arm, as well as practice/warm-up or fatigue effects from always running one tool first or last. It does **not** remove pre-existing familiarity with the demo examples.
> - **Not statistical evidence:** Three tasks with one informed tester establish directional feasibility only; measured customer time-savings require external analysts in the [pilot plan](GTM.md#pilot-plan-4-weeks-23-analysts).

## Setup (~1 minute before starting)

1. Open two browser tabs ready to go (exclude browser startup time):
   - **WITH Crosshold:** [https://crosshold.vercel.app/](https://crosshold.vercel.app/)
   - **WITHOUT Crosshold:** [SEC EDGAR Full-Text Search](https://www.sec.gov/edgar/search/)
2. Have a **stopwatch** ready (phone or desktop).
3. **Randomize the order before Run 1:**
   - Shuffle the 3 tasks (e.g., draw slips `T1`, `T2`, `T3` or run `python3 -c "import random; t=['T1','T2','T3']; random.shuffle(t); print([(x, random.choice(['WITH first','WITHOUT first'])) for x in t])"`).
   - For each task, flip a coin for arm order (`WITH` first vs. `WITHOUT` first). Note: if you want strict balance across 3 tasks, avoid running all 3 of the same arm first, or record the exact coin-flip outcome.
   - Write the planned run order into the results table before timing.

## Timing & stop rules

- **Start the stopwatch** on the first click or keystroke in that arm for the task.
- **Same verification standard in both arms (stop condition):** Stop the stopwatch only when the **answer**, the **filing date**, and the **supporting verbatim passage inside the primary SEC filing** are open and verified on screen.
- **Required verification steps in `WITH Crosshold`:** Do **not** stop on Crosshold's summary card alone. Because the live demo's static snapshot ([`frontend/src/demo.json`](../frontend/src/demo.json)) serves summaries with `null` filing dates on several cards and `source_url` links to issuer EDGAR listings (rather than inline dated filing text), keep the stopwatch running in the **`WITH Crosshold`** arm while you follow the SEC link(s) from Crosshold, open the 10-K(s), and locate the dated passage(s). Both arms must reach the same primary-filing verification before stopping the clock.
- **Stop rule (manual arm):** Cap **`WITHOUT Crosshold` at 10:00 per task**. If the answer, filing date, and dated passage are not confirmed by `10:00`, stop searching and record `>10:00 (capped)`.
- Target total duration: **~10 minutes** for the session if lookups stay ~2–3 minutes each (longer only if a manual task hits the 10-minute cap).

## Tasks (from the live demo's verified examples)

| ID | Task | Verified completion criteria (both arms) |
| --- | --- | --- |
| **T1** | **Southern Company → Chevron (Pascagoula supply)** | Find the retail electricity supply relationship between Southern Company (Mississippi Power) and Chevron's Pascagoula refinery through at least 2038, **and** locate the dated supporting 10-K passage (with filing date) on SEC EDGAR. |
| **T2** | **ConocoPhillips & Chevron (Alba Plant LLC JV stakes)** | Find **both** ConocoPhillips' and Chevron's ownership percentages in **Alba Plant LLC** (do not mix in Chevron's separate Alba *field* interest), **and** locate the dated ConocoPhillips FY2024 10-K passage reporting both Alba Plant LLC percentages (with filing date) on SEC EDGAR. |
| **T3** | **Disney segment shift (three segments)** | Find **when** Walt Disney Company moved from two reportable segments to three segments (Entertainment, Sports, Experiences), **and** locate the dated passages (with filing dates) in the prior two-segment 10-K and the first three-segment 10-K on SEC EDGAR. |

## Results template

- **Date / time run:** _pending_
- **Tester:** Meraj (`n = 1`)
- **Stopwatch:** _pending_
- **Randomized task & arm sequence:** _pending_

| Run order | Task | Arm order (`WITH` / `WITHOUT` first) | Time WITH Crosshold | Time WITHOUT Crosshold (10:00 cap) | Dated passage(s) verified? | Notes (queries tried / friction) |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | | | | | | |
| 2 | | | | | | |
| 3 | | | | | | |

**Summary (fill in after running):**

- Total time WITH Crosshold: _pending_
- Total time WITHOUT Crosshold: _pending_
- Tasks hitting 10:00 manual cap: _pending_
