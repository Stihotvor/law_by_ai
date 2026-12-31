"""Resolve one frozen LLM config per agent from Settings."""

from dataclasses import dataclass, field
from urllib.parse import urlsplit

from config.settings import Settings
from core.llm.errors import LLMConfigError, LLMNotConfiguredError
from core.net import is_http_base_url, is_loopback, require_allowed_host

LLM_AGENTS: tuple[str, ...] = (
    "document_fetcher",
    "document_processor",
    "legal_research",
    "change_tracker",
    "knowledge_graph",
    "analysis",
    "bureaucracy_assistant",
)


@dataclass(frozen=True)
class AgentLLMConfig:
    """LLM endpoint settings for one agent."""

    base_url: str = field(repr=False)
    model: str
    timeout: float
    api_key: str = field(repr=False)


def resolve(settings: Settings, agent_name: str) -> AgentLLMConfig:
    """Build the config for ``agent_name``: per-agent value, else global value."""
    if agent_name not in LLM_AGENTS:
        raise LLMConfigError(f"unknown LLM agent {agent_name!r}")
    model = settings.llm_setting("model", agent_name)
    if not model:
        var = settings.llm_var_name("model", agent_name)
        fallback = settings.llm_var_name("model", None)
        raise LLMNotConfiguredError(
            f"no LLM model for agent {agent_name!r}: set {var} or {fallback}"
        )
    base_url = settings.llm_setting("base_url", agent_name)
    _check_base_url(base_url, agent_name)
    _check_host(base_url, settings.model_host_allowlist, agent_name)
    api_key = settings.llm_setting("api_key", agent_name)
    _check_api_key(api_key, agent_name)
    _check_key_transport(base_url, api_key, agent_name)
    return AgentLLMConfig(
        base_url=base_url,
        model=model,
        timeout=settings.llm_agent_timeout(agent_name),
        api_key=api_key,
    )


def _check_base_url(base_url: str, agent_name: str) -> None:
    """Reject a bad base URL; the message names the agent but never the URL.

    The URL may hold secrets, so it is not echoed.
    """
    if not is_http_base_url(base_url):
        raise LLMConfigError(f"invalid or missing LLM base URL for agent {agent_name!r}")


def _check_host(base_url: str, allowlist: str, agent_name: str) -> None:
    """Refuse a host outside ``MODEL_HOST_ALLOWLIST``; the message never holds the URL."""
    try:
        require_allowed_host(base_url, allowlist)
    except ValueError as exc:
        raise LLMConfigError(f"LLM for agent {agent_name!r}: {exc}") from None


def _check_api_key(api_key: str, agent_name: str) -> None:
    """Reject a key that is not printable ASCII; the message never holds the key."""
    if api_key and not (api_key.isascii() and api_key.isprintable()):
        raise LLMConfigError(f"invalid LLM API key for agent {agent_name!r}")


def _check_key_transport(base_url: str, api_key: str, agent_name: str) -> None:
    """Refuse to send a key over plain http to a host that is not loopback.

    The message names the agent but never the URL.
    """
    parts = urlsplit(base_url)
    if api_key and parts.scheme == "http" and not is_loopback(parts.hostname or ""):
        raise LLMConfigError(
            f"LLM API key for agent {agent_name!r} needs https for a non-loopback host"
        )
