---
status: accepted
---

# ADR-0021: Interface language, answer language and translated texts

## Context

The app gives legal information about Polish law to citizens and expats in Poland.
The law is in Polish. The charter asks for questions across languages and for
Ukrainian and Polish after English. The UI design book asks for Polish labels first.

Today each part handles language in its own way:

| Part | Today |
| --- | --- |
| Labels, buttons, messages | English, written inside the page code |
| Search | Takes Polish, English and Ukrainian questions; quotes Polish text |
| Ask | Guesses from the question: Polish steps if they exist, else English |
| Law on a date | Polish articles; a selector sets the language of the written answer, when written answers are on |
| Procedures | English title and step text, plus an optional Polish step text |

A guess from a short question is wrong at times, and a page that mixes languages is
hard to read. Rebuilding the pages needs one rule, so that each text moves once.

## Decision

### 1. One language setting per person

```mermaid
flowchart TD
    A[Language saved on the account] -->|none saved| B[Language of the browser]
    B -->|not offered| C[Polish]
    A --> L[The person's language]
    B --> L
    C --> L
    L --> U[Labels, buttons, messages, dates]
    L --> P[Procedure texts]
    L --> W[Written answers]
    Q[Question in any language] --> S[Finding the sources]
```

- The person picks the language on the Account page and in the menu. It is saved on
  their account. The login page uses the browser's language.
- Polish is the default, because the main users are citizens of Poland and expats
  there.
- The language of a question changes only how the sources are found, never the
  language of the page or the answer.
- The "Answer language" selector on Law on a date goes away when Ukrainian can be
  picked as a language. Until then it stays, so Ukrainian written answers are not lost.

Polish and English come with the first build. Ukrainian follows as a new message file
and new procedure texts, with no code change.

### 2. The law is shown in Polish only

Law articles, document quotes, titles of acts and short law names stay as the official
source has them, in every language. The app does not translate them. A written answer
may explain them in the person's language and cites the Polish text.

### 3. Message files for the texts of the app

- The app uses gettext. The English sentence in the code is the key. There is one
  message file (`.po`) per other language, in the repository.
- Gettext handles plural forms, which differ in Polish and Ukrainian.
- The translator is chosen per page run from the person's language. It is never set
  for the whole process, because one process serves all people.
- A test fails when a message has no translation in an offered language.
- Logs, telemetry, admin files and documentation stay English.

### 4. A procedure has a Polish main version and translations in one file

- One YAML file holds all language versions of a procedure: title, step text and
  "verify with the office".
- Polish is the main version and is required. English and Ukrainian are
  translations of it and are optional.
- An admin approves the whole revision, not one language at a time. A translation
  that nobody has checked is left out of the file.
- When a Polish field (title, step text or "verify with the office") changes and its
  translation does not, the approval
  page lists it. The admin keeps it (the change did not affect its meaning) or drops
  it. A dropped translation counts as missing, so an urgent correction never waits.
- A missing translation shows the Polish text with a short note that says so.
- Aliases stay one list with phrases of all languages.
- Old revisions stay valid. Their `text` is English and their `text_pl` is Polish.
  A revision without Polish text shows English with a note until it is replaced.
- The storage layout is decided when it is built.

An AI may draft the Polish version or a translation. A person checks it before it
is approved or merged.

A saved answer keeps the quotes in the language it was given in.

## Consequences

- One rule for every page. The language guess in Ask is removed.
- A person who asks in Ukrainian while the app is set to English gets English steps.
- The current procedures are written in English first. Each needs a checked Polish
  version before it follows this rule.
- Every new text in a page needs a message entry and a translation.
- Texts that are part of Streamlit itself (for example the upload box and input hints)
  stay English. The app cannot translate them in a supported way.
- Browser tests must fix the language, and need a run in Polish.
- Translations of legal procedures need a reader who knows the language. Without one,
  that language is left out and Polish is shown.
- A build task adds the setting (a database column), message files, the procedure
  schema and the Polish texts.

## Alternatives Considered

- **Answer in the language of the question** - needs a guess that fails on short or
  mixed questions, and the page around the answer would be in another language.
- **Machine translation of law text** - reads well and can be wrong in a way the
  person cannot see.
- **Require every language before approval** - blocks an urgent correction of the
  Polish text until all translations are ready.
- **English as the default and main version** - the main market is Polish.
- **One file per language** - the versions of a procedure drift apart.
- **Own YAML or JSON message files** - needs own code for plural forms and tools.

## Related

- [ADR-0015](0015-information-only-answers.md) - information, not advice
- [ADR-0020](0020-law-versions-and-temporal-graph.md) - article versions
- [Intention](../intention.md) #30, #60
