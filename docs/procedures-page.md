# Procedures page

This page tells admins how to add, approve and update curated procedures. A procedure is a list of steps for a task, such as getting a PESEL number.

## Where to find the page

Sign in and choose **Procedures** in the menu. Every signed-in user can read the approved procedures. Only admins see the upload form and the history. Admins approve drafts on the **To approve** page.

A version 3 procedure shows the Polish text of each step, then each translation after a label such as "English:". An older procedure shows the English text, then `text_pl` after the label "Polish:". **Download as Markdown** saves the selected procedure as a file with the same texts.

## Prepare the YAML file

A procedure is one YAML file. The file has these keys:

| Key | Meaning |
|---|---|
| `schema_version` | `3` for a Polish file. `1` and `2` are the older English files and stay valid. |
| `slug` | The procedure ID. Use lowercase words joined by hyphens, such as `pesel`. |
| `title` | The procedure name, Polish in version 3. It must not be blank. |
| `translations` | Optional, version 3 only. The title in `en` or `uk`: `en: {title: ...}`. |
| `aliases` | Optional, version 2 and 3. Up to 50 phrases of any language. The assistant finds a procedure only by these phrases. Without them it never shows the procedure. |
| `steps` | A list with at least one step. |

Each step has these keys:

| Key | Meaning |
|---|---|
| `key` | The step ID. Use the same style as `slug`. Each key must be unique in the file. |
| `text` | The step text, Polish in version 3. It must not be blank. |
| `text_pl` | Optional, version 2 only. The reviewed Polish text. The Procedures page shows it below `text`, and a Polish question shows it. Without it the question shows `text`. |
| `source_url` | The source page. It must be an `https` URL without credentials. |
| `last_checked` | The date you checked the source. It must not be in the future. |
| `verify_with_office` | A note that tells the reader to confirm with the office, Polish in version 3. It must not be blank. |
| `translations` | Optional, version 3 only. `text` and `verify_with_office` in `en` or `uk`. |

Other keys are not allowed. For working examples, see the seed files `data/procedures/pesel.yaml`, `data/procedures/residence-card.yaml` and `data/procedures/tax-id.yaml`.

## Polish text and translations

In version 3 the Polish text is the main version and is required. English and Ukrainian are optional translations of it. Leave out a translation that no person has checked.

```yaml
schema_version: 3
slug: pesel
title: "Numer PESEL dla cudzoziemca"
translations:
  en:
    title: "PESEL number for a foreign national"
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

The Ask page answers an English question with the English translation, and a Polish question with the Polish text. Where a translation is missing, it shows the Polish text and says so. The other pages are in English and follow the same rule. An older file has no Polish office note, so a Polish question shows its English note.

The approval page does not yet tell you that a Polish change may have outdated a translation. Check the translations when you change a Polish text.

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

- **New draft.** The content differs from the newest revision. The page saves it as the next revision number.
- **Unchanged.** The content equals the newest revision. The page saves nothing. The revision number and its state stay the same.

A draft is not live. Readers still see the newest approved revision. A procedure that has drafts only is not in their list, and the assistant does not use it.

## Approve a draft

The **To approve** page lists the drafts that are newer than the approved revision, with the waiting documents and the law wordings that are not certain. It shows up to 100 drafts, newest first.

1. Click **Review** at the draft. The page shows its YAML, the changes from the current revision and the history.
2. Check the text.
3. Click **Approve draft**. The button is missing if the page could not load the YAML or the changes.

If another admin approves a revision while you review, your click does not approve the draft. The page shows the new changes, and you can click again.

Readers see the revision right away. Any admin can approve, also the admin who uploaded the draft. An approval is final. To correct a mistake, upload and approve a new file.

You cannot reject or delete a draft. When you approve a newer revision, the older drafts leave the list and stay in the history.

The files that come with the app are approved when they are installed. This is not a review of their text. An app update does not change a procedure whose newest revision comes from an admin, even if that revision is still a draft.

## Read the history

The history lists the revisions of one procedure, newest first. For a procedure that has drafts only, open its draft with **Review** on the **To approve** page to see the history. The page shows up to 100 revisions. Each row shows the revision number, the state, the actor and the time, and who approved the revision and when. A revision that was live before approvals existed has no approver.

To see the content of a revision, choose it in **Show revision**. The page shows the YAML.

To see what changed, choose two revisions in **Compare revision** and **With revision**. Lines that start with `-` are only in the first one. Lines that start with `+` are only in the second one.

## Undo a change

The page has no undo button. To undo a change, choose the old revision in **Show revision**, save the YAML as a file, upload it and approve the draft. The service saves it as a new revision. The old revisions stay in the history.
