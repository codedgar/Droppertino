import os
import struct
import zlib

import pytest

from droppertino.client import _dvzip_compress
from droppertino.config import AirDropConfig
from droppertino.server import AirDropServer, _dvzip_decompress


def get_loopback():
    import ifaddr

    for adapter in ifaddr.get_adapters():
        if adapter.name.startswith("lo"):
            return adapter.name
    return None


def test_server_setup():
    loopback = get_loopback()
    assert loopback is not None, "Could not find loopback interface"
    config = AirDropConfig(interface=loopback)
    server = AirDropServer(config)
    server.start_service()
    # TODO currently no good way of stopping the server
    # server.start_server()


def test_dvzip_decompress_compressed():
    payload = b"hello world " * 10000
    compressed = _dvzip_compress(payload, chunk_size=4096)
    assert _dvzip_decompress(compressed) == payload


def test_dvzip_decompress_mixed_compressed_and_raw():
    cpio_header = b"070701" + b"0" * 104
    random_chunk_1 = os.urandom(131072)
    random_chunk_2 = os.urandom(34132)

    z_header = zlib.compress(cpio_header)
    stream = (
        struct.pack(">I", len(z_header))
        + z_header
        + struct.pack(">I", 0x80000000 | len(random_chunk_1))
        + random_chunk_1
        + struct.pack(">I", 0x80000000 | len(random_chunk_2))
        + random_chunk_2
    )
    assert _dvzip_decompress(stream) == cpio_header + random_chunk_1 + random_chunk_2


def test_dvzip_decompress_truncated():
    with pytest.raises(ValueError):
        _dvzip_decompress(b"\x00\x00")
    with pytest.raises(ValueError):
        _dvzip_decompress(struct.pack(">I", 0x80000010) + b"short")


# --- /Upload and /Ask handler tests (no sockets: the handler is driven with in-memory streams) ---

import email
import io
import plistlib
import sys

import libarchive

from droppertino.server import AirDropServerHandler, _TRANSFERS


def _cpio(files, fmt="cpio"):
    """Build a cpio archive (odc by default) in memory from {name: bytes}."""
    buf = io.BytesIO()
    with libarchive.custom_writer(buf.write, fmt) as archive:
        for name, data in files.items():
            archive.add_file_from_memory(name, len(data), data)
    return buf.getvalue()


def _chunked(body, size=1000):
    out = b""
    for i in range(0, len(body), size):
        part = body[i : i + size]
        out += b"%x\r\n" % len(part) + part + b"\r\n"
    return out + b"0\r\n\r\n"


def _accept(size=0, is_dir=False):
    """Record an accepted Ask, as handle_ask does, and return its TransferID."""
    import time
    import uuid

    tid = str(uuid.uuid4())
    files = [{"name": "x", "size": size, "type": "", "is_dir": is_dir}]
    _TRANSFERS[tid] = (time.monotonic(), {"sender": "Test Mac", "files": files})
    return tid


def _run(method, headers, body, config=None, ask=True):
    if method == "Upload" and ask and "TransferID" not in headers:
        headers = {**headers, "TransferID": _accept(size=len(body))}
    handler = AirDropServerHandler.__new__(AirDropServerHandler)
    handler.rfile = io.BytesIO(body)
    handler.wfile = io.BytesIO()
    handler.headers = email.message_from_string(
        "".join(f"{k}: {v}\r\n" for k, v in headers.items())
    )
    handler.request_version = "HTTP/1.1"
    handler.requestline = f"POST /{method} HTTP/1.1"
    handler.command = "POST"
    handler.path = f"/{method}"
    handler.client_address = ("::1", 0)
    handler.close_connection = False
    handler.config = config
    getattr(handler, f"handle_{method.lower()}")()
    status = handler.wfile.getvalue().split(b"\r\n", 1)[0]
    return int(status.split()[1])


FILES = {"photo.jpg": os.urandom(5000), "note.txt": b"hello" * 100, "._photo.jpg": b"appledouble"}


@pytest.mark.parametrize("encoding", ["length", "chunked"])
@pytest.mark.parametrize("ctype", ["application/x-cpio", "application/x-dvzip"])
def test_upload(tmp_path, monkeypatch, ctype, encoding):
    monkeypatch.setenv("AIRDROP_DIR", str(tmp_path))
    body = _cpio(FILES)
    if ctype == "application/x-dvzip":
        body = _dvzip_compress(body, chunk_size=1024)
    headers = {"Content-Type": ctype}
    if encoding == "chunked":
        headers["Transfer-Encoding"] = "chunked"
        body = _chunked(body)
    else:
        headers["Content-Length"] = str(len(body))
    assert _run("Upload", headers, body) == 200
    assert sorted(os.listdir(tmp_path)) == ["note.txt", "photo.jpg"]  # no ._ sidecar, no staging dir
    assert (tmp_path / "photo.jpg").read_bytes() == FILES["photo.jpg"]


def test_upload_keeps_existing_files(tmp_path, monkeypatch):
    monkeypatch.setenv("AIRDROP_DIR", str(tmp_path))
    (tmp_path / "note.txt").write_bytes(b"old")
    body = _cpio({"note.txt": b"new"})
    assert _run("Upload", {"Content-Type": "application/x-cpio", "Content-Length": str(len(body))}, body) == 200
    assert (tmp_path / "note.txt").read_bytes() == b"old"
    assert (tmp_path / "note 2.txt").read_bytes() == b"new"


@pytest.mark.parametrize(
    "ctype,body",
    [
        ("application/x-cpio", b"\x00not a cpio archive at all" * 10),
        ("application/x-dvzip", struct.pack(">I", 50) + b"not zlib" * 10),
        ("application/x-dvzip", struct.pack(">I", 0x80001000) + b"short"),
    ],
)
def test_upload_malformed(tmp_path, monkeypatch, ctype, body):
    monkeypatch.setenv("AIRDROP_DIR", str(tmp_path))
    assert _run("Upload", {"Content-Type": ctype, "Content-Length": str(len(body))}, body) == 500
    assert os.listdir(tmp_path) == []  # staging dir cleaned up
    assert os.getcwd() != str(tmp_path)


def test_upload_rejects_unknown_type(tmp_path, monkeypatch):
    monkeypatch.setenv("AIRDROP_DIR", str(tmp_path))
    assert _run("Upload", {"Content-Type": "application/zip", "Content-Length": "0"}, b"") == 406


def test_upload_requires_length(tmp_path, monkeypatch):
    monkeypatch.setenv("AIRDROP_DIR", str(tmp_path))
    assert _run("Upload", {"Content-Type": "application/x-cpio"}, b"") == 411


def _ask_body():
    return plistlib.dumps(
        {
            "SenderComputerName": "Test Mac",
            "TransferID": "abc123",
            "Files": [{"FileName": "photo.jpg", "FileSize": 5000, "FileType": "public.jpeg"}],
        },
        fmt=plistlib.FMT_BINARY,
    )


@pytest.mark.skipif(sys.platform == "win32", reason="shell hook")
@pytest.mark.parametrize("exit_code,status", [(0, 200), (1, 403)])
def test_ask_hook(tmp_path, monkeypatch, exit_code, status):
    hook = tmp_path / "hook.sh"
    hook.write_text(f"#!/bin/sh\ncat > {tmp_path}/ask.json\nexit {exit_code}\n")
    hook.chmod(0o755)
    monkeypatch.setenv("AIRDROP_ASK_HOOK", str(hook))
    config = AirDropConfig(computer_name="Receiver")
    body = _ask_body()
    _TRANSFERS.clear()
    assert _run("Ask", {"Content-Length": str(len(body))}, body, config) == status
    assert "Test Mac" in (tmp_path / "ask.json").read_text()
    assert ("abc123" in _TRANSFERS) == (status == 200)


def test_upload_concurrent_not_blocked(tmp_path, monkeypatch):
    """A slow upload (e.g. a big video) must not block another sender's upload."""
    import threading

    monkeypatch.setenv("AIRDROP_DIR", str(tmp_path))
    slow_body = _cpio({"video.mov": os.urandom(200_000)})
    fast_body = _cpio({"photo.jpg": b"x" * 1000})
    r, w = os.pipe()
    results = {}

    def slow():
        handler_rfile = os.fdopen(r, "rb")
        h = AirDropServerHandler.__new__(AirDropServerHandler)
        h.rfile, h.wfile = handler_rfile, io.BytesIO()
        h.headers = email.message_from_string(
            f"Content-Type: application/x-cpio\r\nContent-Length: {len(slow_body)}\r\n"
            f"TransferID: {_accept(size=len(slow_body))}\r\n"
        )
        h.request_version, h.requestline, h.command = "HTTP/1.1", "POST /Upload HTTP/1.1", "POST"
        h.path, h.client_address, h.close_connection, h.config = "/Upload", ("::1", 0), False, None
        h.handle_upload()
        results["slow"] = int(h.wfile.getvalue().split()[1])

    t = threading.Thread(target=slow, daemon=True)
    t.start()
    os.write(w, slow_body[:1000])  # the slow sender stalls mid-body
    done = threading.Event()

    def fast():
        results["fast"] = _run("Upload", {"Content-Type": "application/x-cpio", "Content-Length": str(len(fast_body))}, fast_body)
        done.set()

    threading.Thread(target=fast, daemon=True).start()
    assert done.wait(5), "second upload was blocked by the stalled one"
    assert results["fast"] == 200
    with os.fdopen(w, "wb") as wf:
        wf.write(slow_body[1000:])
    t.join(5)
    assert results["slow"] == 200
    assert sorted(os.listdir(tmp_path)) == ["photo.jpg", "video.mov"]


@pytest.mark.parametrize("fmt", ["cpio", "cpio_newc"])
@pytest.mark.parametrize("ctype", ["application/x-cpio", "application/x-dvzip", "gzip"])
def test_upload_without_final_chunk(tmp_path, monkeypatch, fmt, ctype):
    """Apple senders sometimes hold back the final 0-length chunk until they get the
    response: the upload must complete as soon as the archive itself is complete."""
    import threading

    monkeypatch.setenv("AIRDROP_DIR", str(tmp_path))
    body = _cpio(FILES, fmt)
    if ctype == "application/x-dvzip":
        body = _dvzip_compress(body, chunk_size=1024)
    elif ctype == "gzip":  # gzip'd cpio sent as application/x-cpio
        import gzip

        body, ctype = gzip.compress(body), "application/x-cpio"
    stream = _chunked(body)[: -len(b"0\r\n\r\n")]  # everything but the terminator
    r, w = os.pipe()
    os.write(w, stream)
    results = {}

    def run():
        h = AirDropServerHandler.__new__(AirDropServerHandler)
        h.rfile, h.wfile = os.fdopen(r, "rb"), io.BytesIO()
        h.headers = email.message_from_string(
            f"Content-Type: {ctype}\r\nTransfer-Encoding: chunked\r\nTransferID: {_accept(size=len(body))}\r\n"
        )
        h.request_version, h.requestline, h.command = "HTTP/1.1", "POST /Upload HTTP/1.1", "POST"
        h.path, h.client_address, h.close_connection, h.config = "/Upload", ("::1", 0), False, None
        h.handle_upload()
        results["status"] = int(h.wfile.getvalue().split()[1])

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(5)
    os.close(w)
    assert results.get("status") == 200, "upload waited for the final chunk"
    assert sorted(os.listdir(tmp_path)) == ["note.txt", "photo.jpg"]


def test_upload_needs_accepted_ask(tmp_path, monkeypatch):
    """An upload is refused unless its TransferID names an Ask that was accepted."""
    monkeypatch.setenv("AIRDROP_DIR", str(tmp_path))
    body = _cpio({"pushed.txt": b"hi"})
    headers = {"Content-Type": "application/x-cpio", "Content-Length": str(len(body))}
    assert _run("Upload", headers, body, ask=False) == 403
    assert _run("Upload", {**headers, "TransferID": "never-asked"}, body) == 403
    tid = _accept(size=len(body))
    assert _run("Upload", {**headers, "TransferID": tid}, body) == 200
    assert _run("Upload", {**headers, "TransferID": tid}, body) == 403  # used once
    assert os.listdir(tmp_path) == ["pushed.txt"]


def test_upload_after_ask_expired(tmp_path, monkeypatch):
    import droppertino.server as server

    monkeypatch.setenv("AIRDROP_DIR", str(tmp_path))
    monkeypatch.setattr(server, "_TRANSFER_TTL", -1)
    body = _cpio({"late.txt": b"hi"})
    headers = {"Content-Type": "application/x-cpio", "Content-Length": str(len(body))}
    assert _run("Upload", headers, body) == 403
    assert os.listdir(tmp_path) == []


def test_upload_larger_than_announced(tmp_path, monkeypatch):
    monkeypatch.setenv("AIRDROP_DIR", str(tmp_path))
    body = _cpio({"big.bin": os.urandom((16 << 20) + 200_000)})
    headers = {"Content-Type": "application/x-cpio", "Content-Length": str(len(body)), "TransferID": _accept(size=1000)}
    assert _run("Upload", headers, body) == 500
    assert os.listdir(tmp_path) == []  # spool removed


def test_upload_folder_without_size_has_no_limit():
    from droppertino.server import _upload_limit

    assert _upload_limit({"files": [{"name": "f", "size": 0, "type": "", "is_dir": True}]}) is None
    assert _upload_limit({"files": [{"name": "a", "size": 1000, "type": "", "is_dir": False}]}) == 1100 + (16 << 20)
