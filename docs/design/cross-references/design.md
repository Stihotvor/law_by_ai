# Cross-references: also read the articles that an article points to

Status: approved.

## In short

A law article often says "see article 5". Today the page "Law on a date" shows only the
articles that the search finds. After this change it also shows the articles they point to,
as they read on the same date.

## 1. Who uses what

```mermaid
flowchart TB
    reader["Reader<br/>asks a question and gives the date of the case"]
    app["Law by AI<br/>shows the law as it read on that date"]
    sejm["Sejm website<br/>publishes the law texts"]
    model["Model server (optional, off by default)<br/>writes a short answer"]
    reader --> app
    app -- "once a week" --> sejm
    app -. "only when switched on" .-> model
```

## 2. The parts of the system

```mermaid
flowchart TB
    page["Web app<br/>the page the reader sees"]
    worker["Worker<br/>weekly: downloads laws and builds dated article texts"]
    db[("PostgreSQL<br/>every article, with its dates")]
    vectors[("Qdrant<br/>finds articles close to a question")]
    worker --> db
    worker --> vectors
    page --> vectors
    page --> db
```

This change touches only the web app. It adds no new part and no new stored data.

## 3. Inside the web app

```mermaid
flowchart TB
    q["1. Search<br/>find up to 6 articles for the question"]
    f["2. Follow references (new)<br/>read the articles they point to"]
    w["3. Write (optional)<br/>the model writes three sentences"]
    s["4. Show<br/>found articles, then referred articles"]
    q --> f --> w --> s
```

## 4. How following works

Example (made up): the search finds article 10. Article 10 says "article 5 applies".
Article 5 says "see article 7".

- Step one reads article 5.
- Step two reads article 7.
- Then it stops.

Rules:

- At most 2 steps and 6 extra articles.
- Every article is read as it stood on the date of the case.
- A reference to the same law or to a named code (for example the Labour Code) is followed.
  A reference to any other act is skipped.
- Only laws that the worker has stored can be shown. A missing article is skipped silently.
- Each extra article says which article pointed to it.
- A wording that needs a check is shown with a warning and never sent to the model. An article
  reached only through such a wording is not sent either.
- In doubt, a reference is left out. A wrong article is worse than a missing one.
- When the model is on, it reads 4 found and 2 referred articles at most.

## What this does not do

- It does not follow "the previous article" or "paragraph 2". Only article numbers.
- It does not use the law graph (Memgraph). The graph has no dates, so it cannot say what a
  reference looked like on a given day. References are read from the text of that day.
- We have not measured whether the extra articles make the written answer better.

## How we check it

| Situation | What should happen |
| --- | --- |
| Article 10 points to 5, and 5 points to 7 | Both are shown, each with who pointed to it |
| An article points back to one already shown | It is not shown twice |
| One article points to twenty others | Only 6 are shown |
| A referred wording needs a check | Shown with a warning, not sent to the model |
| "article 10 of the Labour Code" | Read from the Labour Code, not from the law that points to it |
| A reference to some other act | Skipped |
