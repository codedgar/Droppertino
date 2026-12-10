import os
import socket
import ssl
import threading

from opendrop.client import AirDropBrowser
from opendrop.config import AirDropConfig


def get_loopback():
    import ifaddr

    for adapter in ifaddr.get_adapters():
        if adapter.name.startswith("lo"):
            return adapter.name
    return None


def test_browser_setup():
    loopback = get_loopback()
    assert loopback is not None, "Could not find loopback interface"
    config = AirDropConfig(interface=loopback)
    browser = AirDropBrowser(config)
    browser.start()
    browser.stop()


def _tls_handshake(server_ctx, client_ctx):
    server_raw, client_raw = socket.socketpair()
    server_result = {}

    def run_server():
        try:
            with server_ctx.wrap_socket(server_raw, server_side=True) as tls_s:
                tls_s.recv(4)
                tls_s.sendall(b"pong")
                server_result["peer_cert"] = tls_s.getpeercert(binary_form=True)
        except Exception as exc:
            server_result["error"] = exc
        finally:
            server_raw.close()

    thread = threading.Thread(target=run_server)
    thread.start()
    try:
        with client_ctx.wrap_socket(client_raw) as tls_c:
            tls_c.sendall(b"ping")
            assert tls_c.recv(4) == b"pong"
    finally:
        client_raw.close()
        thread.join(timeout=5)

    if "error" in server_result:
        raise server_result["error"]
    return server_result["peer_cert"]


def test_client_ssl_context_omits_self_signed_cert_without_record_data(tmp_path):
    config = AirDropConfig(airdrop_dir=str(tmp_path))
    assert config.record_data is None

    server_ctx = config.get_ssl_context()
    server_ctx.verify_mode = ssl.CERT_OPTIONAL
    server_ctx.load_verify_locations(cafile=config.cert_file)

    peer_cert = _tls_handshake(server_ctx, config.get_client_ssl_context())
    assert peer_cert is None

    # Also verify compatibility with OpenDrop's default server SSL context
    _tls_handshake(config.get_ssl_context(), config.get_client_ssl_context())


def test_client_ssl_context_presents_cert_with_record_data(tmp_path):
    # First create keys, then add a validation_record.cms as extracted for Contacts Only
    AirDropConfig(airdrop_dir=str(tmp_path))
    with open(os.path.join(str(tmp_path), "keys", "validation_record.cms"), "wb") as f:
        f.write(b"dummy-cms-record")

    config = AirDropConfig(airdrop_dir=str(tmp_path))
    assert config.record_data == b"dummy-cms-record"

    server_ctx = config.get_ssl_context()
    server_ctx.verify_mode = ssl.CERT_OPTIONAL
    server_ctx.load_verify_locations(cafile=config.cert_file)

    peer_cert = _tls_handshake(server_ctx, config.get_client_ssl_context())
    assert peer_cert is not None and len(peer_cert) > 0
