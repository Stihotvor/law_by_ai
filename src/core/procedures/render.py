"""Show stored procedure content as text: YAML for one revision, a diff for two. Pure."""

import difflib

import yaml

from .models import RevisionDetail

# PyYAML folds at 80 characters. A folded step text would spread one edit over many diff lines.
_NO_FOLDING = 1_000_000


def revision_yaml(detail: RevisionDetail) -> str:
    """Return the content of a revision as YAML that the import accepts again."""
    return yaml.safe_dump(
        detail.procedure.content(), sort_keys=False, allow_unicode=True, width=_NO_FOLDING
    )


def revision_diff(old: RevisionDetail, new: RevisionDetail) -> str:
    """Return a unified diff of two revisions; empty when their content is equal."""
    lines = difflib.unified_diff(
        revision_yaml(old).splitlines(),
        revision_yaml(new).splitlines(),
        fromfile=f"revision {old.revision}",
        tofile=f"revision {new.revision}",
        lineterm="",
    )
    return "\n".join(lines)
