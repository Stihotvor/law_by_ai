# Search with the article's place in the law

Status: built, waiting for the diff approval.

## The problem

In the first end-to-end test, the article on the limitation period (Art. 118 of the Civil
Code) was missing for an English and a Ukrainian question, and only 4th for the Polish one.

## The change

The search text of an article now says where the article stands in the law.

```mermaid
flowchart TB
    article["Article text"]
    place["Its place: the headings above it"]
    model["Embedding model<br/>title: place | text: article"]
    store["Vector store"]
    question["Question in Polish, English or Ukrainian"]
    result["Articles, best first"]

    place --> model
    article --> model
    model --> store
    question --> store
    store --> result
```

The stored legal text does not change. Only the numbers used for search change. When an article
moves to another place, its numbers are made again.

## Measurement

36 questions: 12 in each language, on 12 articles of the Civil Code, ranked against the 1294
articles that had a wording on 2024-01-01. Model: EmbeddingGemma 2, 8-bit ONNX file. The
page shows the first 6 articles.

| Search text | In the first 6: pl, en, uk | Mean reciprocal rank: pl, en, uk |
| --- | --- | --- |
| Before: no title | 8, 9, 9 | 0.59, 0.52, 0.59 |
| Place above the text | 8, 9, 9 | 0.65, 0.55, 0.50 |
| Place as the title (chosen) | 10, 9, 11 | 0.66, 0.59, 0.61 |

Art. 118, rank for pl, en, uk: 49, 48, 46 before; 14, 11, 6 now.

## What it does not solve

- English and Polish questions on Art. 118 still do not reach the first 6.
- The set is small and was not split into a tuning part and a test part.
- LM Studio with a Q8 file was not measured.

## Upgrade

The vectors go to a new collection. Run `update_law_versions` once.
