"""MODEL_CA_BUNDLE: a private certificate authority for the LLM and embedding servers.

The TLS tests use a real local server, so they also guard the private
``httpx.HTTPTransport._pool`` that ``deadline_transport`` sets.
"""

import json
import shutil
import ssl
import subprocess
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from config.settings import Settings
from core.embeddings import EmbeddingClient, EmbeddingConfigError, EmbeddingError
from core.http_deadline import deadline_transport
from core.llm.client import LLMClient
from core.llm.errors import LLMConfigError, LLMError


def _openssl(*args: str) -> None:
    openssl = shutil.which("openssl")
    assert openssl, "openssl is needed"
    subprocess.run([openssl, *args], check=True, capture_output=True)  # noqa: S603


@pytest.fixture(scope="module")
def pki(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A private CA, a server certificate for 127.0.0.1 and a CRL of the CA."""
    d = tmp_path_factory.mktemp("pki")
    (d / "ca.cnf").write_text(
        "[req]\ndistinguished_name=dn\nprompt=no\nx509_extensions=v3\n[dn]\nCN=Test CA\n"
        "[v3]\nbasicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\n"
        "subjectKeyIdentifier=hash\n"
        "[ca]\ndefault_ca=c\n[c]\ndatabase=" + str(d / "index") + "\ndefault_md=sha256\n"
        "default_crl_days=30\n"
    )
    (d / "leaf.cnf").write_text(
        "basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\nsubjectAltName=IP:127.0.0.1\n"
        "authorityKeyIdentifier=keyid\n"
    )
    (d / "index").write_text("")
    new_key = ("-newkey", "rsa:2048", "-nodes")
    _openssl(
        "req",
        "-x509",
        *new_key,
        "-days",
        "30",
        "-config",
        str(d / "ca.cnf"),
        "-keyout",
        str(d / "ca.key"),
        "-out",
        str(d / "ca.pem"),
    )
    _openssl(
        "req",
        *new_key,
        "-subj",
        "/CN=model",
        "-keyout",
        str(d / "leaf.key"),
        "-out",
        str(d / "leaf.csr"),
    )
    _openssl(
        "x509",
        "-req",
        "-in",
        str(d / "leaf.csr"),
        "-CA",
        str(d / "ca.pem"),
        "-CAkey",
        str(d / "ca.key"),
        "-CAcreateserial",
        "-days",
        "30",
        "-extfile",
        str(d / "leaf.cnf"),
        "-out",
        str(d / "leaf.pem"),
    )
    _openssl(
        "ca",
        "-gencrl",
        "-config",
        str(d / "ca.cnf"),
        "-cert",
        str(d / "ca.pem"),
        "-keyfile",
        str(d / "ca.key"),
        "-out",
        str(d / "crl.pem"),
    )
    return d


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.path.endswith("/embeddings"):
            body = {"data": [{"index": 0, "embedding": [1.0, 0.0]}]}
        else:
            body = {"choices": [{"message": {"content": "hello"}}]}
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture(scope="module")
def server(pki: Path) -> Iterator[int]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(pki / "leaf.pem", pki / "leaf.key")
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def _settings(monkeypatch: pytest.MonkeyPatch, url: str, bundle: str) -> Settings:
    settings = Settings()
    for name, value in {
        "MODEL_CA_BUNDLE": bundle,
        "LLM_BASE_URL": url,
        "LLM_MODEL": "m",
        "LLM_API_KEY": "",
        "EMBEDDING_BASE_URL": url,
        "EMBEDDING_MODEL": "e",
        "EMBEDDING_API_KEY": "",
        "QDRANT_VECTOR_SIZE": "2",
    }.items():
        monkeypatch.setenv(name, value)
    return settings


def _chat(settings: Settings) -> str:
    with LLMClient(settings) as client:
        return client.chat("analysis", [{"role": "user", "content": "hi"}])


def _embed(settings: Settings) -> list[float]:
    with EmbeddingClient(settings) as client:
        return client.embed_query("hi")


def test_private_ca_is_accepted_with_the_bundle(
    monkeypatch: pytest.MonkeyPatch, pki: Path, server: int
) -> None:
    settings = _settings(monkeypatch, f"https://127.0.0.1:{server}/v1", str(pki / "ca.pem"))

    assert _chat(settings) == "hello"
    assert _embed(settings) == [1.0, 0.0]


def test_private_ca_is_refused_without_the_bundle(
    monkeypatch: pytest.MonkeyPatch, pki: Path, server: int
) -> None:
    # SSL_CERT_FILE stays ignored: only the setting adds an authority.
    monkeypatch.setenv("SSL_CERT_FILE", str(pki / "ca.pem"))
    settings = _settings(monkeypatch, f"https://127.0.0.1:{server}/v1", "")

    with pytest.raises(LLMError, match="ConnectError"):
        _chat(settings)
    with pytest.raises(EmbeddingError):
        _embed(settings)


def test_host_name_is_still_checked_with_the_bundle(pki: Path, server: int) -> None:
    # The certificate names 127.0.0.1 only.
    with (
        httpx.Client(transport=deadline_transport(str(pki / "ca.pem"))) as client,
        pytest.raises(httpx.ConnectError, match=r"CERTIFICATE_VERIFY_FAILED.*[Hh]ostname"),
    ):
        client.post(f"https://localhost:{server}/v1/chat/completions", json={})


@pytest.mark.parametrize("bundle", ["missing", "junk", "empty", "crl.pem", "directory"])
def test_bad_bundle_is_a_configuration_error(
    monkeypatch: pytest.MonkeyPatch, pki: Path, tmp_path: Path, bundle: str
) -> None:
    (tmp_path / "junk").write_text("not a certificate")
    (tmp_path / "empty").write_text("")
    (tmp_path / "directory").mkdir()
    path = pki / bundle if bundle == "crl.pem" else tmp_path / bundle
    settings = _settings(monkeypatch, "https://127.0.0.1:1/v1", str(path))

    for call, error in ((_chat, LLMConfigError), (_embed, EmbeddingConfigError)):
        with pytest.raises(error, match="MODEL_CA_BUNDLE") as caught:
            call(settings)
        assert str(path) not in str(caught.value)


def test_injected_transport_does_not_read_the_bundle(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(monkeypatch, "https://127.0.0.1:1/v1", "/no/such/file")
    ok = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"choices": [{"message": {"content": "x"}}]})
    )

    with LLMClient(settings, transport=ok) as client:
        assert client.chat("analysis", [{"role": "user", "content": "hi"}]) == "x"
    EmbeddingClient(settings, transport=ok).close()


@pytest.mark.parametrize("bundled", [False, True])
def test_verification_stays_on(pki: Path, bundled: bool) -> None:
    transport = deadline_transport(str(pki / "ca.pem") if bundled else "")

    context = transport._pool._ssl_context  # pyright: ignore

    assert context is not None
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname
    assert context.verify_flags & ssl.VERIFY_X509_STRICT
