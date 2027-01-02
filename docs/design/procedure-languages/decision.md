# Procedure files in several languages

## Goal
One procedure file holds a Polish main version and translations (ADR-0021, decision 4).

## File format (schema version 3)
```yaml
schema_version: 3
slug: pesel
title: "Polish title"
translations:
  en:
    title: "English title"
aliases: ["PESEL", "PESEL number"]
steps:
  - key: check-who-must-apply
    text: "Polish step text."
    verify_with_office: "Polish office note."
    translations:
      en:
        text: "English step text."
        verify_with_office: "English office note."
    source_url: https://example.gov.pl/
    last_checked: 2027-01-02
```
- `title`, `text` and `verify_with_office` are Polish and required.
- `translations` is optional. Its languages are `en` and `uk`. Each field in it is optional.
- A translated step text has the 4000-character cap of `text`, because it can be saved as a quote.
- Version 3 has no `text_pl`. Versions 1 and 2 have no `translations` and stay valid.

## Which text a reader gets
| Revision | Polish reader | English reader |
|---|---|---|
| 3 | main text | translation; a missing field shows Polish with a note |
| 1 and 2 | `text_pl`, else English, always with a note: title and office note are English | `text` |

Until the language setting exists, Ask keeps its guess from the question, and the other pages are
English.

## Storage
The revision content holds the file as JSON. The live tables get one new column each,
`procedure.translations` and `procedure_step.translations` (JSONB, an object, default `{}`).
Downgrade stops while a version 3 procedure exists, because older code cannot read it.

## Not in this change
- A saved answer keeps its quotes but not the note. History shows it without one.
- The approval page does not yet list translations that a Polish change may have outdated.
- The Polish texts of the shipped procedures. They need the owner's check before a merge.
