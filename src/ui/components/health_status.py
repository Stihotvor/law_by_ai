"""Sidebar line with the app health.

An admin sees the state of the backing services and the model servers. Another signed-in
user sees only what a model server that is down means for them.
"""

from __future__ import annotations

import streamlit as st

from core.health import default_probes, health, model_probes
from core.security.rbac import is_admin
from ui.components.auth import current_role

CACHE_TTL_S = 10

# What a user loses, by model server. No server name, address or key.
_USER_NOTICES = {
    "embedding": "Search is partial: only the word search works now.",
    "llm": "No written answers now: only the articles are shown.",
}


@st.cache_data(ttl=CACHE_TTL_S)
def _cached_health() -> dict[str, str]:
    # One call, so that all probes share one deadline.
    return health({**default_probes(), **model_probes()})


@st.cache_data(ttl=CACHE_TTL_S)
def _cached_model_health() -> dict[str, str]:
    return health(model_probes())


def _line(result: dict[str, str]) -> str:
    down = [name for name, state in result.items() if name != "status" and state == "down"]
    suffix = f" ({', '.join(down)} down)" if down else ""
    return f"Health: {result['status']}{suffix}"


def render_health_status() -> None:
    """Render the health of the role in the sidebar; render nothing for a visitor."""
    role = current_role()
    if not role:
        return
    if is_admin(role):
        st.sidebar.caption(_line(_cached_health()))
        return
    result = _cached_model_health()
    for name, notice in _USER_NOTICES.items():
        if result.get(name) == "down":
            st.sidebar.caption(notice)
