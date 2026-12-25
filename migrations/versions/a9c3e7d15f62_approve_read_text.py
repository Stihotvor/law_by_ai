"""approve_document: approve only the text that the admin read

``approve_document`` gets the SHA-256 of the text that the page showed. It locks the row,
compares the stored text, and changes the status only when they are the same. The
function without this argument is dropped, so no caller can approve an unread text.

Revision ID: a9c3e7d15f62
Revises: f28b6d0e1a42
Create Date: 2026-12-25 16:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a9c3e7d15f62"
down_revision: str | Sequence[str] | None = "f28b6d0e1a42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Frozen literals: this revision must not change if the model changes.
APP_ROLE = "lawbyai_app"
AUTH_ROLE = "lawbyai_auth"

NEW = "public.approve_document(text, text, text, text)"
# The hash is ``core.content_hash.text_digest``. ``IS NOT TRUE`` also stops a NULL hash.
NEW_SQL = """
CREATE FUNCTION public.approve_document(p_id text, p_area text, p_actor text, p_hash text)
  RETURNS text
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
  v_tenant public.legal_document.tenant_id%TYPE;
  v_status public.legal_document.status%TYPE;
  v_content public.legal_document.content%TYPE;
BEGIN
  SELECT tenant_id, status, content INTO v_tenant, v_status, v_content
    FROM public.legal_document WHERE id = p_id FOR NO KEY UPDATE;
  IF NOT FOUND THEN
    RETURN 'missing';
  END IF;
  IF (encode(sha256(convert_to(v_content, 'UTF8')), 'hex') = p_hash) IS NOT TRUE THEN
    RETURN 'changed';
  END IF;
  IF v_status <> 'needs_review' THEN
    RETURN 'unchanged';
  END IF;
  UPDATE public.legal_document
     SET status = 'approved', area = coalesce(p_area, area)
   WHERE id = p_id;
  INSERT INTO public.document_review_audit (document_id, tenant_id, action, actor)
  VALUES (p_id, v_tenant, 'approve', p_actor);
  RETURN 'approved';
END
$$
"""

OLD = "public.approve_document(text, text, text)"
# Frozen copy from revision c9d4b72e15a8.
OLD_SQL = """
CREATE FUNCTION public.approve_document(p_id text, p_area text, p_actor text)
  RETURNS text
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
  v_tenant public.legal_document.tenant_id%TYPE;
BEGIN
  UPDATE public.legal_document
     SET status = 'approved', area = coalesce(p_area, area)
   WHERE id = p_id AND status = 'needs_review'
  RETURNING tenant_id INTO v_tenant;
  IF FOUND THEN
    INSERT INTO public.document_review_audit (document_id, tenant_id, action, actor)
    VALUES (p_id, v_tenant, 'approve', p_actor);
    RETURN 'approved';
  END IF;
  PERFORM 1 FROM public.legal_document WHERE id = p_id;
  RETURN CASE WHEN FOUND THEN 'unchanged' ELSE 'missing' END;
END
$$
"""


def _replace(old: str, new: str, new_sql: str) -> None:
    """Drop *old* as its owner, then create *new* for the app role only."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f"SET LOCAL ROLE {AUTH_ROLE}")
    op.execute(f"DROP FUNCTION {old}")
    op.execute("RESET ROLE")
    op.execute(new_sql)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {new} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {new} TO {APP_ROLE}")
    op.execute(f"ALTER FUNCTION {new} OWNER TO {AUTH_ROLE}")


def upgrade() -> None:
    """Replace the function with the one that compares the text."""
    _replace(OLD, NEW, NEW_SQL)


def downgrade() -> None:
    """Bring back the function that approves by id only."""
    _replace(NEW, OLD, OLD_SQL)
