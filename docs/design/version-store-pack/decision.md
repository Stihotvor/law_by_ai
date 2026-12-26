# Pack the document version repository

**Requirement.** The number of files must not grow without end. No version is lost, also while a
fetch saves one or when the run is killed.

**Contract.** `GitVersionRepository.pack()` returns `False` when there is no repository or another
run holds `pack.lock`. It raises `VersionStoreError` on a git error or after `PACK_TIMEOUT_S`
(600 s). The task `pack_document_versions` runs each night at 03:40.

**Decision.** `git repack -a -d --keep-unreachable` with one thread and small windows. `git gc` was
rejected: it prunes, and pruning can race with a save. Refs are not packed, so a killed run can
leave no `packed-refs.lock`. Erasing the texts of removed documents is a separate task; it has to
delete the objects from the pack.

**Measured.** 53 law texts, 10 versions each, cloud machine with 4 threads: 41.2 MB in 1662 files
became 3.4 MB in 79 files in 2.6 s. The largest git process used 61 MB.

**QA.** `tests/integration/tasks/test_pack_versions.py`: history kept, no repository, a second run,
a run stopped by the time limit. Passed.
