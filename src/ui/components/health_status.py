"""Admin-only sidebar line with the app health (PostgreSQL, Redis and Qdrant)."""

from __future__ import annotations

import streamlit as st

from core.health import health
from core.security.rbac import is_admin
from ui.components.auth import current_role

CACHE_TTL_S = 10


@st.cache_data(ttl=CACHE_TTL_S)
def _cached_health() -> dict[str, str]:
    return health()


def _line(result: dict[str, str]) -> str:
    down = [name for name, state in result.items() if name != "status" and state == "down"]
    suffix = f" ({', '.join(down)} down)" if down else ""
    return f"Health: {result['status']}{suffix}"


def render_health_status() -> None:
    """Render the health line in the sidebar for admins; render nothing for others."""
    if not is_admin(current_role()):
        return
    st.sidebar.caption(_line(_cached_health()))
