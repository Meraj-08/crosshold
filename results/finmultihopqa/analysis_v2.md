# FinMultiHopQA v2 · Evidence retrieval and answer quality

Hybrid gained **15.47 percentage points of Recall@10**, **11.70 points of whole-chain retrieval** and **5.83 points of judged accuracy** over plain vector. Filtering alone achieved similar results. Against vector_filtered, hybrid had **no significant wins or losses** across the seven type, hop and topology subgroups on any of the four metrics. All 28 intervals included zero. This leaves room for smaller effects.

The frozen retrieval report covers four arms. Only 388 local selfgraph_stock rows were present at inspection, so its full-split results are unavailable. The balanced 360-question test subset provides a separate five-arm comparison. Its mix differs from the full population. The recorded judge was the alternate, unofficial gpt-5.6-luna judge.

## Results by question group

Each row averages questions equally. Recall measures the fraction of exact gold passage IDs in the first ten results. Whole-chain requires all gold IDs. Correct requires 10/10. Each dimension partitions the same questions, so counts overlap across dimensions.

Columns follow the same order throughout. Filtered means vector_filtered, No walk means hybrid_no_walk and Stock means selfgraph_stock.


### Full retrieval · Recall@10 % / whole-chain %

| Group | n | Vector | Filtered | No walk | Hybrid |
| --- | ---: | ---: | ---: | ---: | ---: |
| all | 1948 | 42.98 / 22.13 | 58.77 / 34.39 | 58.38 / 33.62 | 58.44 / 33.83 |
| qualitative | 880 | 48.88 / 25.57 | 62.58 / 39.20 | 62.50 / 38.86 | 62.67 / 39.09 |
| quantitative | 1068 | 38.11 / 19.29 | 55.63 / 30.43 | 54.98 / 29.31 | 54.96 / 29.49 |
| 2-hop | 562 | 46.17 / 29.00 | 63.35 / 44.66 | 63.17 / 44.31 | 63.08 / 44.13 |
| 3-hop | 1386 | 41.68 / 19.34 | 56.91 / 30.23 | 56.43 / 29.29 | 56.57 / 29.65 |
| cross_company | 502 | 27.56 / 6.97 | 40.11 / 17.13 | 40.27 / 17.53 | 40.50 / 17.73 |
| cross_year | 826 | 48.61 / 29.30 | 64.67 / 39.47 | 64.20 / 38.26 | 64.14 / 38.74 |
| intra_doc | 620 | 47.96 / 24.84 | 66.02 / 41.61 | 65.27 / 40.48 | 65.38 / 40.32 |

### Test answers · Correct % / mean score out of 10

| Group | n | Vector | Filtered | No walk | Hybrid | Stock |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| all | 360 | 8.61 / 3.60 | 14.17 / 4.45 | 15.28 / 4.47 | 14.44 / 4.44 | 8.61 / 3.47 |
| qualitative | 180 | 8.89 / 4.12 | 12.78 / 4.65 | 13.33 / 4.71 | 14.44 / 4.68 | 8.89 / 4.21 |
| quantitative | 180 | 8.33 / 3.07 | 15.56 / 4.24 | 17.22 / 4.23 | 14.44 / 4.19 | 8.33 / 2.73 |
| 2-hop | 120 | 12.50 / 3.41 | 23.33 / 4.70 | 24.17 / 4.67 | 22.50 / 4.67 | 16.67 / 3.56 |
| 3-hop | 240 | 6.67 / 3.69 | 9.58 / 4.32 | 10.83 / 4.37 | 10.42 / 4.32 | 4.58 / 3.42 |
| cross_company | 120 | 3.33 / 3.03 | 4.17 / 3.60 | 4.17 / 3.58 | 3.33 / 3.48 | 5.83 / 3.14 |
| cross_year | 120 | 7.50 / 3.34 | 14.17 / 4.34 | 15.00 / 4.41 | 15.00 / 4.42 | 8.33 / 3.21 |
| intra_doc | 120 | 15.00 / 4.42 | 24.17 / 5.40 | 26.67 / 5.42 | 25.00 / 5.40 | 11.67 / 4.06 |

### Test retrieval only · Recall@10 % / whole-chain %

| Group | n | Vector | Filtered | No walk | Hybrid | Stock |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| all | 360 | 41.11 / 21.39 | 56.99 / 32.78 | 57.69 / 33.89 | 57.41 / 33.89 | 37.64 / 16.94 |
| qualitative | 180 | 47.04 / 23.89 | 58.52 / 36.11 | 60.00 / 37.78 | 59.81 / 37.78 | 47.59 / 22.78 |
| quantitative | 180 | 35.19 / 18.89 | 55.46 / 29.44 | 55.37 / 30.00 | 55.00 / 30.00 | 27.69 / 11.11 |
| 2-hop | 120 | 40.42 / 24.17 | 62.08 / 41.67 | 63.33 / 43.33 | 63.33 / 43.33 | 40.42 / 25.00 |
| 3-hop | 240 | 41.46 / 20.00 | 54.44 / 28.33 | 54.86 / 29.17 | 54.44 / 29.17 | 36.25 / 12.92 |
| cross_company | 120 | 30.83 / 9.17 | 41.81 / 13.33 | 43.19 / 15.00 | 43.47 / 15.00 | 28.19 / 5.83 |
| cross_year | 120 | 47.50 / 30.83 | 66.81 / 44.17 | 67.78 / 46.67 | 66.67 / 46.67 | 44.44 / 25.00 |
| intra_doc | 120 | 45.00 / 24.17 | 62.36 / 40.83 | 62.08 / 40.00 | 62.08 / 40.00 | 40.28 / 20.00 |

## Paired differences

Hybrid minus each baseline, with 95% percentile intervals from the merged scorer outputs (2,000 paired question resamples, seed 20261213). **Bold** indicates that zero falls outside the interval before display rounding. Differences use percentage points except for the 0–10 score. These exploratory comparisons have no multiple-testing adjustment.

### Hybrid minus vector

| Group | Recall@10 | Whole-chain | Correct | Mean score |
| --- | ---: | ---: | ---: | ---: |
| all | **+15.47 [13.97, 16.86]** | **+11.70 [9.91, 13.50]** | **+5.83 [2.78, 8.89]** | **+0.84 [0.57, 1.11]** |
| qualitative | **+13.79 [11.69, 15.91]** | **+13.52 [10.68, 16.48]** | **+5.56 [1.11, 10.56]** | **+0.56 [0.17, 0.92]** |
| quantitative | **+16.85 [14.97, 18.79]** | **+10.21 [7.87, 12.55]** | **+6.11 [2.22, 10.56]** | **+1.12 [0.72, 1.56]** |
| 2-hop | **+16.90 [13.97, 20.02]** | **+15.12 [11.39, 19.04]** | **+10.00 [5.00, 15.83]** | **+1.26 [0.69, 1.88]** |
| 3-hop | **+14.89 [13.26, 16.55]** | **+10.32 [8.37, 12.41]** | **+3.75 [0.42, 7.50]** | **+0.63 [0.33, 0.93]** |
| cross_company | **+12.95 [10.36, 15.67]** | **+10.76 [7.57, 13.74]** | +0.00 [-3.33, 3.33] | **+0.45 [0.03, 0.84]** |
| cross_year | **+15.54 [13.34, 17.70]** | **+9.44 [6.54, 12.23]** | **+7.50 [3.33, 12.50]** | **+1.08 [0.60, 1.58]** |
| intra_doc | **+17.42 [14.81, 19.92]** | **+15.48 [12.26, 18.87]** | **+10.00 [3.33, 17.50]** | **+0.98 [0.47, 1.57]** |

### Hybrid minus vector_filtered

| Group | Recall@10 | Whole-chain | Correct | Mean score |
| --- | ---: | ---: | ---: | ---: |
| all | -0.33 [-0.81, 0.16] | -0.56 [-1.33, 0.21] | +0.28 [-2.22, 2.78] | -0.01 [-0.17, 0.14] |
| qualitative | +0.09 [-0.66, 0.89] | -0.11 [-1.36, 1.14] | +1.67 [-2.22, 5.56] | +0.03 [-0.24, 0.27] |
| quantitative | -0.67 [-1.33, -0.00] | -0.94 [-1.97, 0.00] | -1.11 [-4.44, 1.67] | -0.05 [-0.23, 0.12] |
| 2-hop | -0.27 [-1.25, 0.71] | -0.53 [-1.96, 0.71] | -0.83 [-5.00, 3.33] | -0.03 [-0.27, 0.20] |
| 3-hop | -0.35 [-0.94, 0.18] | -0.58 [-1.52, 0.36] | +0.83 [-2.08, 4.17] | +0.00 [-0.20, 0.20] |
| cross_company | +0.40 [-0.66, 1.46] | +0.60 [-0.60, 1.99] | -0.83 [-4.17, 1.67] | -0.12 [-0.34, 0.10] |
| cross_year | -0.52 [-1.13, 0.14] | -0.73 [-1.94, 0.48] | +0.83 [-2.50, 4.17] | +0.08 [-0.22, 0.38] |
| intra_doc | -0.65 [-1.61, 0.22] | -1.29 [-2.74, 0.16] | +0.83 [-5.00, 6.67] | +0.00 [-0.28, 0.28] |

## Failure counts

Filtering reduced wrong-company cases from 4 to 3 and wrong-year cases from 51 to 38. Both hybrid variants recorded 3 and 36, respectively. The walk changed neither count. The largest change was missing evidence (617 for vector, 294 for filtered and 298 for hybrid). Partial chains became more frequent.

The scorer assigns one outcome per question. Some gold hits short of all count as incomplete. With zero hits, missing evidence means a target filing was reached or retrieval was empty. Wrong year means the right company in another filing, using dataset labels that can differ from actual fiscal years. Wrong company means no target company was reached in nonempty results.

For Partial or Incorrect answers the table describes retrieval alongside the verdict. Complete means all evidence was retrieved but the answer still fell short. These counts cannot establish why generation failed.

### Failed retrievals out of 1,948

| Arm | Total | Wrong company | Wrong year | Missing evidence | Incomplete |
| --- | ---: | ---: | ---: | ---: | ---: |
| vector | 1517 | 4 | 51 | 617 | 845 |
| vector_filtered | 1278 | 3 | 38 | 294 | 943 |
| hybrid_no_walk | 1293 | 3 | 36 | 296 | 958 |
| hybrid | 1289 | 3 | 36 | 298 | 952 |

### Answers below 10 out of 360

| Arm | Total | Wrong company | Wrong year | Missing evidence | Incomplete | Complete |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| vector | 329 | 1 | 14 | 119 | 139 | 56 |
| vector_filtered | 309 | 1 | 12 | 53 | 157 | 86 |
| hybrid_no_walk | 305 | 1 | 12 | 53 | 151 | 88 |
| hybrid | 308 | 1 | 12 | 56 | 152 | 87 |
| selfgraph_stock | 329 | 10 | 17 | 112 | 147 | 43 |

## Citation quality on 360 answers

Recall and precision average exact ID overlap divided by gold and cited set sizes respectively. Empty citations score zero and fail the final check. That check requires at least one citation and every cited ID to be both retrieved and gold. It allows omitted gold IDs and does not assess prose. No arm cited an unretrieved ID.

| Arm | Recall % | Precision % | Empty | All retrieved and gold |
| --- | ---: | ---: | ---: | ---: |
| vector | 37.64 | 33.00 | 8 | 46/360 (12.78%) |
| vector_filtered | 52.13 | 43.60 | 3 | 63/360 (17.50%) |
| hybrid_no_walk | 53.01 | 44.46 | 2 | 68/360 (18.89%) |
| hybrid | 52.92 | 44.21 | 3 | 70/360 (19.44%) |
| selfgraph_stock | 35.69 | 35.02 | 25 | 60/360 (16.67%) |

Sources include [full retrieval](scores_v2_retrieval.json), [test retrieval](scores_v2_test.json), [judged test](scores_v2_test_judged.json) and the matching frozen records. [Aggregate JSON](analysis_v2.json) stores rates as fractions.
