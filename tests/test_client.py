import os
import socket
import ssl
import threading

from droppertino.client import AirDropBrowser
from droppertino.config import AirDropConfig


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


# --- sending: multi-file uploads, folder flag, Accept timeout ---

import gzip
import io
import plistlib

import libarchive

from droppertino.client import AirDropClient, build_upload_body
from droppertino.config import AirDropReceiverFlags
from droppertino.server import _dvzip_decompress


def _archive_names(cpio_data):
    with libarchive.memory_reader(cpio_data) as archive:
        return {entry.pathname.lstrip("./"): b"".join(entry.get_blocks()) for entry in archive}


def _files(tmp_path):
    a, b = tmp_path / "a.txt", tmp_path / "b.bin"
    a.write_bytes(b"alpha" * 100)
    b.write_bytes(os.urandom(3000))
    return [str(a), str(b)]


def test_upload_body_dvzip_multiple_files(tmp_path):
    files = _files(tmp_path)
    body, ctype = build_upload_body(files, AirDropReceiverFlags.SUPPORTS_DVZIP)
    assert ctype == "application/x-dvzip"
    entries = _archive_names(_dvzip_decompress(body))
    assert entries == {"a.txt": b"alpha" * 100, "b.bin": open(files[1], "rb").read()}


def test_upload_body_gzip_without_dvzip_flag(tmp_path):
    files = _files(tmp_path)
    body, ctype = build_upload_body(files, AirDropReceiverFlags.SUPPORTS_MIXED_TYPES)
    assert ctype == "application/x-cpio"
    assert set(_archive_names(gzip.decompress(body))) == {"a.txt", "b.bin"}


def _client(monkeypatch, calls):
    client = AirDropClient(AirDropConfig(computer_name="Sender"), ("::1", 1))

    def fake_post(url, body, headers=None, timeout=None):
        calls.append({"url": url, "body": body, "headers": headers, "timeout": timeout})
        return True, b""

    monkeypatch.setattr(client, "send_POST", fake_post)
    return client


def test_ask_waits_for_a_person_and_lists_every_file(tmp_path, monkeypatch):
    files = _files(tmp_path)
    (tmp_path / "folder").mkdir()
    calls = []
    client = _client(monkeypatch, calls)
    monkeypatch.chdir("/")  # the folder flag must not depend on the cwd
    assert client.send_ask(files + [str(tmp_path / "folder")])
    ask = plistlib.loads(calls[0]["body"])
    assert calls[0]["timeout"] == AirDropClient.ask_timeout >= 120
    assert [f["FileName"] for f in ask["Files"]] == ["a.txt", "b.bin", "folder"]
    assert [f["FileIsDirectory"] for f in ask["Files"]] == [False, False, True]


def test_send_upload_multiple_files_one_transfer(tmp_path, monkeypatch):
    files = _files(tmp_path)
    calls = []
    client = _client(monkeypatch, calls)
    client.receiver_flags = AirDropReceiverFlags.SUPPORTS_DVZIP
    client.transfer_id = "T1"
    assert client.send_upload(files)
    (call,) = calls
    assert call["url"] == "/Upload"
    assert call["headers"]["TransferID"] == "T1"
    assert call["headers"]["TotalBytes"] == str(500 + 3000)
    assert set(_archive_names(_dvzip_decompress(call["body"]))) == {"a.txt", "b.bin"}
    # a large upload must not be cut off by the default 30 s socket timeout
    assert call["timeout"] >= 30 + len(call["body"]) / AirDropClient.upload_min_rate


# --- folders and same-name items ---

from droppertino.client import transfer_names


def _tree(tmp_path):
    root = tmp_path / "Holiday"
    (root / "day1").mkdir(parents=True)
    (root / "day1" / "beach.jpg").write_bytes(b"jpg" * 100)
    (root / "notes.txt").write_bytes(b"sunny")
    (root / "empty").mkdir()
    os.symlink("/etc/passwd", root / "link")  # must not be sent
    return root


def test_upload_body_folder_recursive(tmp_path):
    root = _tree(tmp_path)
    body, _ = build_upload_body([str(root)], AirDropReceiverFlags.SUPPORTS_DVZIP)
    with libarchive.memory_reader(_dvzip_decompress(body)) as archive:
        entries = {e.pathname.lstrip("./"): (e.isdir, b"".join(e.get_blocks())) for e in archive}
    assert entries == {
        "Holiday": (True, b""),
        "Holiday/day1": (True, b""),
        "Holiday/day1/beach.jpg": (False, b"jpg" * 100),
        "Holiday/empty": (True, b""),
        "Holiday/notes.txt": (False, b"sunny"),
    }


def test_ask_describes_folder(tmp_path, monkeypatch):
    root = _tree(tmp_path)
    calls = []
    client = _client(monkeypatch, calls)
    assert client.send_ask([str(root)])
    (entry,) = plistlib.loads(calls[0]["body"])["Files"]
    assert entry["FileIsDirectory"] is True
    assert entry["FileType"] == "public.folder"
    assert entry["FileSize"] == 300 + 5


def test_same_name_items_stay_distinct(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    one, two = tmp_path / "a" / "photo.jpg", tmp_path / "b" / "photo.jpg"
    one.write_bytes(b"one")
    two.write_bytes(b"two")
    files = [str(one), str(two)]
    assert transfer_names(files) == ["photo.jpg", "photo 2.jpg"]
    calls = []
    client = _client(monkeypatch, calls)
    client.send_ask(files)
    assert [f["FileName"] for f in plistlib.loads(calls[0]["body"])["Files"]] == ["photo.jpg", "photo 2.jpg"]
    body, _ = build_upload_body(files, AirDropReceiverFlags.SUPPORTS_DVZIP)
    assert _archive_names(_dvzip_decompress(body)) == {"photo.jpg": b"one", "photo 2.jpg": b"two"}
