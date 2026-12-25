# Procedures page

This page tells admins how to add and update curated procedures. A procedure is a list of steps for a task, such as getting a PESEL number.

## Where to find the page

Sign in as an admin. Open the admin menu and choose **Procedures**. Other roles do not see this entry.

## Prepare the YAML file

A procedure is one YAML file. The file has these keys:

| Key | Meaning |
|---|---|
| `schema_version` | `2`, or `1` for a file without `aliases` and `text_pl`. |
| `slug` | The procedure ID. Use lowercase words joined by hyphens, such as `pesel`. |
| `title` | The procedure name. It must not be blank. |
| `aliases` | Optional, version 2 only. Up to 50 phrases, English and Polish. The assistant finds a procedure only by these phrases. Without them it never shows the procedure. |
| `steps` | A list with at least one step. |

Each step has these keys:

| Key | Meaning |
|---|---|
| `key` | The step ID. Use the same style as `slug`. Each key must be unique in the file. |
| `text` | The step text. It must not be blank. |
| `text_pl` | Optional, version 2 only. The reviewed Polish text. A Polish question shows it. Without it the question shows `text`. |
| `source_url` | The source page. It must be an `https` URL without credentials. |
| `last_checked` | The date you checked the source. It must not be in the future. |
| `verify_with_office` | A note that tells the reader to confirm with the office. It must not be blank. |

Other keys are not allowed. For working examples, see the seed files `data/procedures/pesel.yaml`, `data/procedures/residence-card.yaml` and `data/procedures/tax-id.yaml`.

## Choose aliases

The Ask page finds a procedure only by its aliases. A procedure that you upload or edit is not found there until its file has aliases. It still shows on the Procedures page. This is also true for a procedure that you uploaded before aliases existed.

To add aliases, set `schema_version: 2`, add an `aliases` list to the file and upload it again:

```yaml
schema_version: 2
slug: pesel
title: PESEL number for a foreign national
aliases:
  - "PESEL number"
  - "numer PESEL"
```

The `steps` list follows, as before.

An alias matches when the question holds all of its words, in any order. Polish endings do not matter: `karta pobytu` also finds "kartę pobytu". Use the words that only this procedure has. A general alias, such as `application`, matches questions about other procedures.

## File size limits

The service accepts a file of up to 256 KiB. The Streamlit upload widget is stricter. It accepts a file of up to 1 MB for the whole app. Keep each file under 256 KiB. The file must be UTF-8 text.

## Upload a file

1. Open the Procedures page.
2. Choose the YAML file in the **Procedure YAML file** field.
3. Click **Import**.

If the file is not valid, the page shows the error. When the error belongs to one step, the page names the step key. Nothing is saved until the file is valid.

## Read the result

The page shows one of two results:

- **New revision.** The content differs from the current revision. The page saves it as the next revision number.
- **Unchanged.** The content equals the current revision. The page saves nothing. The revision number stays the same.

An upload goes live at once. There is no draft or approval step. Readers see the new revision right away.

## Read the history

The history lists the revisions of one procedure, newest first. The page shows up to 100 revisions. Each row shows the revision number, the actor and the time.

To see the content of a revision, choose it in **Show revision**. The page shows the YAML.

To see what changed, choose two revisions in **Compare revision** and **With revision**. Lines that start with `-` are only in the first one. Lines that start with `+` are only in the second one.

## Undo a change

The page has no undo button. To undo a change, choose the old revision in **Show revision**, save the YAML as a file and upload it. The service saves it as a new revision. The old revisions stay in the history.
