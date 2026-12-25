# Polish procedure data: aliases and Polish step text

## Goal
A Polish question finds its procedure. A question about one procedure never gets another one.
A deployment without a model never shows an outage because of a tie.

## Causes found in the browser
| Question | Shown | Cause |
|---|---|---|
| "How do I get a PESEL number at the municipal office?" | the tax procedure, 0.76 | The tax title also holds "PESEL" and "number". The score added every shared word of the step text, so the step word "municipal" put tax (0.755) over PESEL (0.702). |
| "How to apply for a PESEL number?" | "The assistant is not available" | The step word "apply" made a near tie (0.703 and 0.674). A near tie calls the model. With no model set, `LLMConfigError` became `BureaucracyAssistantError`, which the page shows as an outage. |
| "Jak złożyć wniosek o zezwolenie na pobyt czasowy?" | no reliable answer | The data was English only. All scores were 0.0. |

## Decision
- **Data.** Schema version 2 adds `aliases` (at most 50 phrases) to a procedure and `text_pl` to a
  step. Version 1 files stay valid and cannot carry these fields.
- **Matching.** Only aliases count. An alias matches when the question holds all of its words, in any
  order. Words are compared by their folded spelling and their Morfeusz base forms, so "kartę pobytu"
  finds "karta pobytu". Title and step text are no evidence: they caused both wrong results.
- **Score.** `n / (n + 0.5)` for `n` matched question words: 0.67 for one, 0.80 for two.
- **Two procedures match.** If the words of one are only a part of the words of the other ("PESEL"
  inside "PESEL or NIP"), the shorter one is halved and stays below 0.5. Otherwise the question names
  both, both get the lower score, and the existing near-tie rule asks the model.
- **No model configured.** `LLMNotConfiguredError` (a kind of `LLMConfigError`) means that no model is
  set. The agent then refuses the tie. It does not guess, because the page does not show the
  runner-up. A wrong URL, a bad key or a failed call is still `BureaucracyAssistantError`.
- **Text.** A Polish question gets `text_pl`, or the English text when it is empty. The saved
  citation quotes the text that the user saw.

## Contract (checked against the code)
| Call | Output | Errors |
|---|---|---|
| `parse_procedure_yaml` | `Procedure` with `aliases: tuple[str, ...]`, `Step.text_pl: str \| None` | `ProcedureValidationError(source, step_key, reason)` |
| `Procedure.content()` | JSON content of a revision row. Version 1 leaves the new keys out, so it equals the rows stored earlier and a re-import changes nothing | none |
| `ProcedureService.list_procedures()` | summaries with `aliases` | `ProcedureStoreError` |
| `LexicalRetriever.search` | candidates from one list call. It loads no procedure | `ProcedureStoreError` |
| `LLMClient.chat` | text | `LLMNotConfiguredError`, `LLMConfigError`, `LLMError` |

`text_pl` has the 4000-character cap of `text`, because it is saved as a citation quote.
An alias must be printable text: the database CHECK joins the items with a control character.

## The Polish text is not reviewed
`text-pl-draft/` holds one ready file for each seed procedure. An AI wrote each `text_pl`.
The seed files hold no `text_pl`, so a Polish question shows the English steps until the owner acts.
To ship a file: review it, remove the three comment lines at the top and copy it over
`data/procedures/<slug>.yaml`. A test checks that a draft differs from its seed only in `text_pl`.

The aliases are in the seed files. They are search phrases and no user sees them.

## Eval
30 English, 30 Polish, 10 off-topic and 10 advice questions (`src/evals/bureaucracy_assistant.py`).
The Polish questions were written before the aliases. No model was used.

| Set | First run | After one more alias |
|---|---|---|
| English | 29 of 30 | 29 of 30 |
| Polish | 29 of 30 | 30 of 30 |
| No steps | 20 of 20 | 20 of 20 |

The added alias is "numer PESEL lub NIP" (with its English form). The English miss is "Do I get a PESEL
automatically if I register my residence in Poland?": the set expects tax-id, the agent answers pesel.
One author wrote the questions and the aliases, so real users will score lower.

## Known limits
- "How do I get a permanent residence permit?" gets the temporary permit procedure, as before. No
  procedure for the permanent permit exists.
- A Polish word typed without its diacritics matches only if an alias has the same spelling.
- A question that names two procedures needs a model, or the user must ask about one of them.
- After the upgrade, a version 1 procedure that an admin uploaded is not matched until it gets aliases.
