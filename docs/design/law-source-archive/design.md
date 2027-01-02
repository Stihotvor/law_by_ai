# Keeping the official law files

Status: approved by the owner on 2027-01-02, with the recommended choice (A) for all three.

## In short

The system will keep every file it downloads from the official source. It will download a
file again only when the source says that it changed.

## The words used here

- **The Sejm API** is the public service of the Polish parliament. It gives the official text
  of each law as a web page (HTML) or a PDF, with a short record about it.
- **An act** is one published law. An **amending act** changes an earlier one.
- A **consolidated text** is a law printed again with its changes put in.
- **Article versions** are what the page "Law on a date" shows: how each article read on a day.

## What happens today

| What | What we keep | What we download again |
| --- | --- | --- |
| Article versions (every Sunday, and **Update laws now**) | The finished article wordings | **Every source file, each time** |
| A law or web page that an admin fetches into Documents | The plain text and its earlier texts. Not the original file | The whole file, on each fetch |
| A file that an admin uploads | The plain text. The file is deleted | Cannot be done: the admin uploads it again |
| Names of related laws | The name, in the database | Nothing |
| Search vectors and the graph of laws | Built from the database | Nothing |

For the six laws that the example setup loads, one run of the article versions reads about
730 amending acts and up to 64 consolidated texts. That is about 1,600 requests, at least
13 minutes of waiting between requests, and about 470 MB.

This has three costs:

1. A better text reader (a fix for tables, or for article labels) needs the whole download again.
2. If the source changes or removes a file, we cannot show what we built from.
3. A run fails when the source is slow or down, also for files that never change.

## The proposal

### Who talks to whom

```mermaid
flowchart TB
    admin([Admin])
    reader([Reader])
    app[Law by AI]
    sejm[(Sejm API<br/>official law files)]
    admin -->|loads and updates laws| app
    reader -->|reads laws, asks questions| app
    app -->|downloads only new or changed files| sejm
```

Nothing changes for the reader. The admin gets faster updates.

### The parts inside

```mermaid
flowchart TB
    sejm[(Sejm API)]
    subgraph app[Law by AI]
        worker[Background worker]
        archive[Source archive<br/>new part of the worker]
        files[(File store, SeaweedFS<br/>the files, compressed)]
        db[(PostgreSQL<br/>list of files, article versions, documents)]
    end
    worker -->|asks for a file| archive
    archive -->|only if missing or changed| sejm
    archive -->|saves and reads files| files
    archive -->|records address, time, checksum| db
    worker -->|writes the results| db
```

The file store already runs in the stack. The database gets one new list: for each file, its
address, when we received it, its size and its checksum. The checksum is a short fingerprint
of the content. It shows that a file we read back is the one we saved.

These are public laws, so every organisation (tenant) shares them.

### Reading one file

```mermaid
flowchart TB
    ask[The worker needs a file] --> have{Saved already?}
    have -->|no| get[Download it from the Sejm]
    have -->|yes| changed{Did the Sejm report<br/>a change since?}
    changed -->|no| use[Use the saved copy]
    changed -->|yes| get
    get --> save[Save it, then record it]
    save --> use
```

A saved file is never overwritten. A changed file is saved next to the old one.

### The weekly update

1. Ask the Sejm which acts changed since the last good run. In one test week it listed 226.
2. Read the record of each loaded law again. It lists the new amending acts.
3. Read again the record of each act that had no web page text, because one may have appeared.
4. Download what is new or changed, and only that.
5. Build the article versions from the saved files.

An admin can also start a **full check** that downloads everything again and compares. It is
the way out if the change list of the Sejm misses something.

Only a whole file is saved. If the file store is down, the run goes on and downloads as before.

If the Sejm is down, the run fails as today and the earlier article versions stay. The records
of the acts are saved too, so from step 2 a rebuild after a change of our own code can read
everything from the saved copies and work without the Sejm. Step 1 still asks for the records.

## What this does not do

- It does not bring a law up to today. Many newest texts are PDF only, and the article reader
  cannot read PDF yet. Keeping those files is the first step toward that.
- It does not keep uploaded files or fetched web pages. They can hold personal data, and the
  rule for erasing it is not decided yet.
- It changes nothing that a reader sees.

## Delivery steps

Each step is one pull request.

1. The source archive, used by the article versions. The first run downloads and saves. The
   record of each act is still read on each run, and a text is downloaded again only when the
   record has a new change date. So a text that the Sejm corrects without a new change date
   leaves the article versions as they were until the full check of step 2.
2. The weekly update asks for changes only. The full check. A rebuild without the Sejm.
3. An admin's fetch of an official act uses the archive too, so the original file is kept.
   Each build of article versions records the checksums of the files it read.

Until step 3, only the weekly update writes to the archive, one run at a time. So the files of
a build are the newest saved before it, unless the log says that a file could not be saved. A
second writer makes that unsafe, which is why step 3 adds the record.

Each step adds tests. Step 1 also adds the file store to the backup instructions, because
old copies cannot be downloaded again.

## Choices for the owner

The recommended answer is first in each.

### 1. How much law to collect?

| Choice | What you get | Cost |
| --- | --- | --- |
| **A. What we load** | The six laws and their sources, plus what an admin fetches | About 50 MB compressed for the web page texts |
| B. All statutes (acts of type "Ustawa") | A new law can be added without waiting for a download | Size and time not measured |
| C. The whole Journal of Laws | Also every regulation and notice, about 98,000 acts | One to two days of downloading, size not measured |

A can grow into B or C later with no change of the design.

### 2. Which file forms to keep?

| Choice | What you get | Extra for the six laws |
| --- | --- | --- |
| **A. Web page text, and the PDF where there is no web page text** | Everything we can read now, and what we need to read PDF later | About 80 MB |
| B. Both, always | The PDF is the official printed form of every act | About 1.1 GB |
| C. Web page text only | Smallest | Nothing |

### 3. Keep old copies when a source file changes?

| Choice | What you get |
| --- | --- |
| **A. Keep all** | We can show what each answer was built from. Changes are rare, so it stays small |
| B. Keep the newest only | Less storage, no history |

## How the numbers were measured

On 2027-01-02, against the Sejm API. Counts are the references of the six laws. Sizes come
from a random sample of 40 amending acts and 10 consolidated texts, so they are estimates.
Web page text compresses about 11 times (measured on two large texts). The API states a limit
of 60 requests a second; we send at most 2. The change list (`/eli/changes/acts?since=`)
answered in this test. The Polish API guide that we read does not describe it.
