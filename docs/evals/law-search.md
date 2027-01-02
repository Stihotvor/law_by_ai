# Law search quality

Where the expected article ranks in the search of the page 'Law on a date'.
Written by `scripts/eval_law_search.py`. Do not edit the numbers by hand.
The questions are few for each law, so one question moves a law row a lot. The rows of a
law do not compare with older measurements on that law alone: the other laws compete.

## Run

- Day asked: 2024-04-01
- Questions: d092b8f71dff
- Model: text-embedding-embeddinggemma-2 (onnx-community/embeddinggemma-2-ONNX model_quantized (8-bit), local server, cloud container)
- Vector size: 768
- Query prefix: `task: search result | query: `
- Document prefix: `title: none | text: `
- Lowest similarity: 0.3
- CPU: Intel(R) Xeon(R) Processor @ 2.10GHz

Two runs compare only when these lines and the builds below are the same.

| Law | Act | Covered to | Build |
| --- | --- | --- | --- |
| Ustawa z dnia 25 lutego 1964 r. - Kodeks rodzinny i opiekuńczy | DU/1964/59 | 2025-10-07 | 255ee319c644 |
| Ustawa z dnia 23 kwietnia 1964 r. - Kodeks cywilny | DU/1964/93 | 2025-07-12 | 779f03155395 |
| Ustawa z dnia 26 czerwca 1974 r. Kodeks pracy | DU/1974/141 | 2024-08-08 | 398e1b402e8f |
| Ustawa z dnia 26 lipca 1991 r. o podatku dochodowym od osób fizycznych | DU/1991/350 | 2024-06-10 | c9c01623c557 |
| Ustawa z dnia 3 grudnia 2010 r. o wdrożeniu niektórych przepisów Unii Europejskiej w zakresie równego traktowania | DU/2010/1700 | 2025-05-31 | 0f4a0351d34c |
| Ustawa z dnia 12 grudnia 2013 r. o cudzoziemcach | DU/2013/1650 | 2024-08-08 | fb54f7960eca |

## By language

| Language | First 4 | First 6 | First 15 | Written answer reads it |
| --- | --- | --- | --- | --- |
| pl | 32 of 44 (0.73) | 37 of 44 (0.84) | 40 of 44 (0.91) | 28 of 44 (0.64) |
| en | 29 of 44 (0.66) | 35 of 44 (0.80) | 37 of 44 (0.84) | 24 of 44 (0.55) |
| uk | 31 of 44 (0.70) | 35 of 44 (0.80) | 37 of 44 (0.84) | 27 of 44 (0.61) |
| all | 92 of 132 (0.70) | 107 of 132 (0.81) | 114 of 132 (0.86) | 79 of 132 (0.60) |

## By law

| Law | First 4 | First 6 | First 15 | Written answer reads it |
| --- | --- | --- | --- | --- |
| Ustawa z dnia 25 lutego 1964 r. - Kodeks rodzinny i opiekuńczy | 17 of 18 (0.94) | 17 of 18 (0.94) | 17 of 18 (0.94) | 17 of 18 (0.94) |
| Ustawa z dnia 23 kwietnia 1964 r. - Kodeks cywilny | 29 of 42 (0.69) | 33 of 42 (0.79) | 34 of 42 (0.81) | 29 of 42 (0.69) |
| Ustawa z dnia 26 czerwca 1974 r. Kodeks pracy | 16 of 18 (0.89) | 17 of 18 (0.94) | 18 of 18 (1.00) | 16 of 18 (0.89) |
| Ustawa z dnia 26 lipca 1991 r. o podatku dochodowym od osób fizycznych | 10 of 18 (0.56) | 13 of 18 (0.72) | 14 of 18 (0.78) | 5 of 18 (0.28) |
| Ustawa z dnia 3 grudnia 2010 r. o wdrożeniu niektórych przepisów Unii Europejskiej w zakresie równego traktowania | 6 of 18 (0.33) | 11 of 18 (0.61) | 14 of 18 (0.78) | 7 of 18 (0.39) |
| Ustawa z dnia 12 grudnia 2013 r. o cudzoziemcach | 14 of 18 (0.78) | 16 of 18 (0.89) | 17 of 18 (0.94) | 5 of 18 (0.28) |

## Rank of the expected article

A written answer reads the first 4 of the first 6 hits that need no review.

| Act | Article | pl | en | uk | In review |
| --- | --- | --- | --- | --- | --- |
| DU/1964/93 | 10 | 1 | 1 | 1 |  |
| DU/1964/93 | 23 | 1 | 1 | 2 |  |
| DU/1964/93 | 554 | not in 15 | not in 15 | not in 15 |  |
| DU/1964/93 | 1007 | 6 | 4 | not in 15 |  |
| DU/1964/93 | 118 | 4 | not in 15 | 4 |  |
| DU/1964/93 | 415 | 2 | 5 | 1 |  |
| DU/1964/93 | 481 | 1 | 1 | 1 |  |
| DU/1964/93 | 556 | 4 | not in 15 | 5 |  |
| DU/1964/93 | 673 | 5 | 4 | 4 |  |
| DU/1964/93 | 888 | 1 | 1 | 1 |  |
| DU/1964/93 | 898 | 2 | 1 | 2 |  |
| DU/1964/93 | 941 | 15 | not in 15 | not in 15 |  |
| DU/1964/93 | 991 | 4 | 2 | 4 |  |
| DU/1964/93 | 1015 | 1 | 1 | 1 |  |
| DU/1964/59 | 1 | 1 | 2 | 3 |  |
| DU/1964/59 | 56 | 3 | 1 | 1 |  |
| DU/1964/59 | 84 | 1 | 1 | 1 |  |
| DU/1964/59 | 118 | 1 | 2 | 1 |  |
| DU/1964/59 | 133 | 1 | 2 | 1 |  |
| DU/1964/59 | 135 | 2 | not in 15 | 1 |  |
| DU/1974/141 | 25^1 | 1 | 1 | 7 |  |
| DU/1974/141 | 36 | 1 | 1 | 2 |  |
| DU/1974/141 | 94^3 | 3 | 1 | 2 |  |
| DU/1974/141 | 129 | 1 | 1 | 6 |  |
| DU/1974/141 | 154 | 1 | 1 | 1 |  |
| DU/1974/141 | 180 | 3 | 3 | 1 |  |
| DU/1991/350 | 3 | 7 | 5 | not in 15 | yes |
| DU/1991/350 | 6 | 1 | 1 | 1 |  |
| DU/1991/350 | 27 | 5 | 6 | 2 |  |
| DU/1991/350 | 27f | 1 | 1 | 1 | yes |
| DU/1991/350 | 30c | not in 15 | not in 15 | not in 15 |  |
| DU/1991/350 | 45 | 1 | 1 | 1 | yes |
| DU/2013/1650 | 87 | 1 | 1 | 1 |  |
| DU/2013/1650 | 114 | 2 | 5 | 4 |  |
| DU/2013/1650 | 159 | 3 | 1 | 4 | yes |
| DU/2013/1650 | 195 | 2 | 2 | 1 | yes |
| DU/2013/1650 | 211 | 3 | 3 | 3 | yes |
| DU/2013/1650 | 302 | 6 | not in 15 | 7 | yes |
| DU/2010/1700 | 3 | 1 | 2 | 2 |  |
| DU/2010/1700 | 8 | 6 | 13 | 6 |  |
| DU/2010/1700 | 9 | 13 | 5 | 5 |  |
| DU/2010/1700 | 13 | not in 15 | 15 | not in 15 | yes |
| DU/2010/1700 | 14 | not in 15 | 6 | not in 15 | yes |
| DU/2010/1700 | 15 | 1 | 1 | 1 |  |
