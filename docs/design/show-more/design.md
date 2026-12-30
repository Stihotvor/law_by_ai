# "Show more" on the page "Law on a date"

Status: approved.

## The problem

The page shows six articles. In the second end-to-end test the article on the limitation
period (Art. 118) ranked 14th for a Polish and an English question, so the reader never saw it.

## The change

```mermaid
flowchart TB
    question["Question and date"]
    search["Search: the 15 nearest articles"]
    first["The first 6 are shown"]
    refs["Referred articles and the written answer<br/>use these 6 only"]
    button["Button: Show more"]
    rest["The other articles, up to 9"]

    question --> search
    search --> first
    first --> refs
    first --> button
    button --> rest
```

The button makes no new search and no model call, and costs no question from the quota. An
article already listed among the referred ones is not listed twice.

## Why 15

In the measurement of 36 questions (`../place-in-search/design.md`) the expected article was in
the first 6 for 30 questions, in the first 10 for 32 and in the first 15 for 34.

## What it does not solve

The ranking is the same. How a question is worded still moves an article far up or down.

## Test cases

| Case | Expected |
| --- | --- |
| Nine articles found | Six shown, a button "Show more (3)" |
| Click the button | All nine, no new search |
| A new question | Six again |
| Six or fewer found | No button |
| A later article is already a referred one | Listed once |
