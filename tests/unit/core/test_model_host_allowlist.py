"""MODEL_HOST_ALLOWLIST: the LLM and embedding clients call only listed hosts."""

import httpx
import pytest

from config.settings import Settings
from core.embeddings import EmbeddingClient, EmbeddingConfigError
from core.llm.client import LLMClient
from core.llm.errors import LLMConfigError
from core.net import require_allowed_host

AGENT = "bureaucracy_assistant"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("config.settings.load_env", lambda: None)
    for name in ("MODEL_HOST_ALLOWLIST", "LLM_API_KEY", "EMBEDDING_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv(f"LLM_BASE_URL_{AGENT.upper()}", raising=False)
    monkeypatch.setenv("LLM_MODEL", "test-model")


def _no_request(request: httpx.Request) -> httpx.Response:
    raise AssertionError("a request left the client")


@pytest.mark.parametrize(
    ("url", "allowlist"),
    [
        ("http://anything.example/v1", ""),
        ("http://Models.Example:8080/v1", "other, models.example "),
        ("http://127.0.0.1:11434/v1", "127.0.0.1"),
        ("http://[::1]:1234/v1", "::1"),
        ("http://[::1]:1234/v1", "[0:0:0:0:0:0:0:1]"),
        ("https://bücher.example/v1", "xn--bcher-kva.example"),
        ("https://xn--bcher-kva.example/v1", "Bücher.example"),
        ("http://host.docker.internal:1234/v1", "host.docker.internal"),
        ("http://ollama_server:1234/v1", "ollama_server"),
    ],
)
def test_listed_host_passes(url: str, allowlist: str) -> None:
    require_allowed_host(url, allowlist)


@pytest.mark.parametrize(
    "url",
    [
        "http://evil.example/v1",
        "http://sub.models.example/v1",
        "http://models.example.evil.example/v1",
        "http://models.example./v1",
        "http://localhost/v1",
        " http://models.example/v1",
    ],
)
def test_unlisted_host_fails_without_echoing_the_url(url: str) -> None:
    with pytest.raises(ValueError, match="MODEL_HOST_ALLOWLIST") as caught:
        require_allowed_host(url, "models.example")
    assert "example" not in str(caught.value)


@pytest.mark.parametrize(
    "allowlist",
    [
        " ",
        ",",
        "models.example,http://other",
        "models.example,other:80",
        "models.example,other/v1",
        "models.example,*.other",
        "models.example,a@other",
        "models.example,[not-an-ip]",
        "models.example,a b",
    ],
)
def test_bad_list_fails_even_when_another_entry_matches(allowlist: str) -> None:
    with pytest.raises(ValueError, match="MODEL_HOST_ALLOWLIST"):
        require_allowed_host("http://models.example/v1", allowlist)


def test_url_that_httpx_cannot_read_fails_without_echoing_it() -> None:
    with pytest.raises(ValueError, match="MODEL_HOST_ALLOWLIST") as caught:
        require_allowed_host("http://\uff21\uff22.example/v1", "models.example")
    assert "example" not in str(caught.value)


def test_llm_call_to_unlisted_host_makes_no_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL_HOST_ALLOWLIST", "models.example")
    monkeypatch.setenv("LLM_BASE_URL", "http://models.example/v1")
    monkeypatch.setenv(f"LLM_BASE_URL_{AGENT.upper()}", "http://evil.example/v1")
    client = LLMClient(Settings(), transport=httpx.MockTransport(_no_request))
    with pytest.raises(LLMConfigError, match="MODEL_HOST_ALLOWLIST"):
        client.chat(AGENT, [{"role": "user", "content": "hi"}])


def test_llm_call_to_listed_host_is_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL_HOST_ALLOWLIST", "models.example")
    monkeypatch.setenv("LLM_BASE_URL", "http://models.example/v1")
    reply = {"choices": [{"message": {"content": "ok"}}]}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=reply))
    client = LLMClient(Settings(), transport=transport)
    assert client.chat(AGENT, [{"role": "user", "content": "hi"}]) == "ok"


def test_embedding_client_refuses_an_unlisted_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL_HOST_ALLOWLIST", "models.example")
    monkeypatch.setenv("EMBEDDING_BASE_URL", "http://evil.example/v1")
    with pytest.raises(EmbeddingConfigError, match="MODEL_HOST_ALLOWLIST"):
        EmbeddingClient(Settings(), transport=httpx.MockTransport(_no_request))


def test_embedding_client_accepts_a_listed_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL_HOST_ALLOWLIST", "models.example")
    monkeypatch.setenv("EMBEDDING_BASE_URL", "http://models.example/v1")
    EmbeddingClient(Settings(), transport=httpx.MockTransport(_no_request)).close()
