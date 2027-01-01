# Law search quality

Where the expected article ranks in the search of the page 'Law on a date'.
Written by `scripts/eval_law_search.py`. Do not edit the numbers by hand.
The questions are few for each law, so one question moves a law row a lot. The rows of a
law do not compare with older measurements on that law alone: the other laws compete.

## Run

- Day asked: 2024-04-01
- Questions: 678f77f687bf
- Model: text-embedding-embeddinggemma-2 (onnx-community/embeddinggemma-2-ONNX model_quantized (8-bit), local server, cloud container)
- Vector size: 768
- Query prefix: `task: search result | query: `
- Document prefix: `title: none | text: `
- Lowest similarity: 0.3
- CPU: Intel(R) Xeon(R) Processor @ 2.30GHz

Two runs compare only when these lines and the builds below are the same.

| Law | Act | Covered to | Build |
| --- | --- | --- | --- |
| Ustawa z dnia 25 lutego 1964 r. - Kodeks rodzinny i opiekuńczy | DU/1964/59 | 2025-10-07 | d2d89149673f |
| Ustawa z dnia 23 kwietnia 1964 r. - Kodeks cywilny | DU/1964/93 | 2025-07-12 | fafac66765d9 |
| Ustawa z dnia 26 czerwca 1974 r. Kodeks pracy | DU/1974/141 | 2024-08-08 | 20c48c418ec0 |
| Ustawa z dnia 26 lipca 1991 r. o podatku dochodowym od osób fizycznych | DU/1991/350 | 2024-06-10 | 75e9a32c8c08 |
| Ustawa z dnia 3 grudnia 2010 r. o wdrożeniu niektórych przepisów Unii Europejskiej w zakresie równego traktowania | DU/2010/1700 | 2025-05-31 | e9d00d08924f |
| Ustawa z dnia 12 grudnia 2013 r. o cudzoziemcach | DU/2013/1650 | 2024-08-08 | ea242fcd83c0 |

## By language

| Language | First 4 | First 6 | First 15 | Written answer reads it |
| --- | --- | --- | --- | --- |
| pl | 33 of 42 (0.79) | 34 of 42 (0.81) | 38 of 42 (0.90) | 28 of 42 (0.67) |
| en | 29 of 42 (0.69) | 33 of 42 (0.79) | 36 of 42 (0.86) | 25 of 42 (0.60) |
| uk | 32 of 42 (0.76) | 37 of 42 (0.88) | 37 of 42 (0.88) | 28 of 42 (0.67) |
| all | 94 of 126 (0.75) | 104 of 126 (0.83) | 111 of 126 (0.88) | 81 of 126 (0.64) |

## By law

| Law | First 4 | First 6 | First 15 | Written answer reads it |
| --- | --- | --- | --- | --- |
| Ustawa z dnia 25 lutego 1964 r. - Kodeks rodzinny i opiekuńczy | 16 of 18 (0.89) | 17 of 18 (0.94) | 17 of 18 (0.94) | 17 of 18 (0.94) |
| Ustawa z dnia 23 kwietnia 1964 r. - Kodeks cywilny | 28 of 36 (0.78) | 30 of 36 (0.83) | 32 of 36 (0.89) | 28 of 36 (0.78) |
| Ustawa z dnia 26 czerwca 1974 r. Kodeks pracy | 17 of 18 (0.94) | 18 of 18 (1.00) | 18 of 18 (1.00) | 17 of 18 (0.94) |
| Ustawa z dnia 26 lipca 1991 r. o podatku dochodowym od osób fizycznych | 12 of 18 (0.67) | 13 of 18 (0.72) | 14 of 18 (0.78) | 6 of 18 (0.33) |
| Ustawa z dnia 3 grudnia 2010 r. o wdrożeniu niektórych przepisów Unii Europejskiej w zakresie równego traktowania | 7 of 18 (0.39) | 10 of 18 (0.56) | 13 of 18 (0.72) | 9 of 18 (0.50) |
| Ustawa z dnia 12 grudnia 2013 r. o cudzoziemcach | 14 of 18 (0.78) | 16 of 18 (0.89) | 17 of 18 (0.94) | 4 of 18 (0.22) |

## Rank of the expected article

A written answer reads the first 4 of the first 6 hits that need no review.

| Act | Article | pl | en | uk | In review |
| --- | --- | --- | --- | --- | --- |
| DU/1964/93 | 10 | 1 | 1 | 1 |  |
| DU/1964/93 | 23 | 1 | 1 | 2 |  |
| DU/1964/93 | 118 | 7 | not in 15 | 4 |  |
| DU/1964/93 | 415 | 2 | 5 | 3 |  |
| DU/1964/93 | 481 | 1 | 4 | 1 |  |
| DU/1964/93 | 556 | 4 | not in 15 | 5 |  |
| DU/1964/93 | 673 | 4 | 4 | 4 |  |
| DU/1964/93 | 888 | 1 | 1 | 1 |  |
| DU/1964/93 | 898 | 2 | 2 | 2 |  |
| DU/1964/93 | 941 | 15 | not in 15 | not in 15 |  |
| DU/1964/93 | 991 | 4 | 1 | 4 |  |
| DU/1964/93 | 1015 | 1 | 1 | 1 |  |
| DU/1964/59 | 1 | 1 | 2 | 3 |  |
| DU/1964/59 | 56 | 4 | 2 | 3 |  |
| DU/1964/59 | 84 | 1 | 1 | 1 |  |
| DU/1964/59 | 118 | 2 | 3 | 2 |  |
| DU/1964/59 | 133 | 1 | 6 | 1 |  |
| DU/1964/59 | 135 | 4 | not in 15 | 1 |  |
| DU/1974/141 | 25^1 | 1 | 1 | 3 |  |
| DU/1974/141 | 36 | 1 | 1 | 2 |  |
| DU/1974/141 | 94^3 | 4 | 1 | 2 |  |
| DU/1974/141 | 129 | 1 | 2 | 6 |  |
| DU/1974/141 | 154 | 1 | 1 | 1 |  |
| DU/1974/141 | 180 | 2 | 1 | 1 |  |
| DU/1991/350 | 3 | 9 | 5 | not in 15 | yes |
| DU/1991/350 | 6 | 1 | 1 | 1 |  |
| DU/1991/350 | 27 | 1 | 3 | 1 |  |
| DU/1991/350 | 27f | 1 | 1 | 1 | yes |
| DU/1991/350 | 30c | not in 15 | not in 15 | not in 15 |  |
| DU/1991/350 | 45 | 1 | 1 | 1 | yes |
| DU/2013/1650 | 87 | 1 | 1 | 1 |  |
| DU/2013/1650 | 114 | 2 | 5 | 6 |  |
| DU/2013/1650 | 159 | 2 | 1 | 3 | yes |
| DU/2013/1650 | 195 | 3 | 2 | 1 | yes |
| DU/2013/1650 | 211 | 3 | 3 | 2 | yes |
| DU/2013/1650 | 302 | not in 15 | 13 | 3 | yes |
| DU/2010/1700 | 3 | 2 | 2 | 2 |  |
| DU/2010/1700 | 8 | 6 | 11 | 5 |  |
| DU/2010/1700 | 9 | 13 | 4 | 5 |  |
| DU/2010/1700 | 13 | not in 15 | not in 15 | not in 15 | yes |
| DU/2010/1700 | 14 | not in 15 | 8 | not in 15 | yes |
| DU/2010/1700 | 15 | 1 | 1 | 1 |  |
