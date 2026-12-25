# Bureaucracy assistant eval report

## Goal
The owner can judge the answers of the assistant in one file. The file shows each result, the
steps, the citations and the link status, and suggests a `min_confidence`.

## Decision
- `scripts/eval_bureaucracy.py` runs all questions with the real retriever and agent on the seed
  files. It uses no database and no model, so a run takes about a second and gives the same result.
- `docs/evals/bureaucracy.md` has one row for each question. The Judgement column starts empty. The
  script never writes a judgement of its own.
- A rerun reads the old file and keeps a judgement while the question, the expected and the actual
  result stay the same. A changed result clears it, because the owner judged another answer. A value
  other than `correct` or `wrong` stops the run before the file changes.
- `--check-links` sends one GET to each distinct link and follows redirects. Without the flag each
  link shows "not checked". A failed link is listed and gives exit code 1.
- Ten Ukrainian questions are new. The Polish set came with the aliases.

## Contract (checked against the code)
| Call | Input | Output and errors |
|---|---|---|
| `BureaucracyAssistantAgent.answer` | a question of at most 4000 characters | `Checklist` or `NoReliableAnswer`. The fake model raises `LLMNotConfiguredError`, so a tie is a refusal |
| `ProcedureService` | a read-only repository with `get` and `list` | the seed procedures at revision 1 |
| `httpx.Client.stream("GET", url)` | the `source_url` of a step | the status, or the class name of an `httpx.HTTPError` |

## Findings
- Ukrainian: 7 of 10. A question matches only by PESEL, NIP or MOS in Latin letters. "Як отримати карту
  побиту?" gets no answer. The user of a matched question sees English steps. Ukrainian aliases are
  outside the alias issue, which names English and Polish.
- `min_confidence`: 0.5 stays. The set gives the same result from 0.1 to 0.6.

## Open for the owner
- Fill the Judgement column. The target is 90 percent correct.
- Run `--check-links` from a network that reaches the gov.pl sites. No link was checked here, because
  the build environment blocks these hosts.
