# Law on a date: say which laws are loaded

## Problem
A reader whose question needs a law that is not loaded gets articles of other laws. A result
names the laws searched, but the form says nothing before the question is asked. A result also
does not name a loaded law that was left out because it has no wording for the date.

## Design
- Above the form: each loaded law and the last day whose amendments it includes, with the note
  that the page cannot tell which law the question needs.
- In a result: "Not searched for this date: ..." names each loaded law with no wording then.
- A date that no loaded law covers gets an error. No search runs and no quota is spent.
- A build is saved before it is indexed, so the form and each result say that a loaded law can
  be missing from the search, in part or in full. The page does not check the index.
- A law with no article text on the date does not count as searched.
- The page does not try to detect which law a question needs.

## Test cases
| Case | Expected |
| --- | --- |
| Page opened | Every loaded law is listed |
| A loaded law has no wording for the date | The result names it as not searched |
| Every loaded law has a wording | No "Not searched" line |
| No loaded law has a wording | An error, no search |
