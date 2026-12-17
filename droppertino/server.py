"""
OpenDrop: an open source AirDrop implementation
Copyright (C) 2018  Milan Stute
Copyright (C) 2018  Alexander Heinrich

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""
import io
import os
import json
import logging
import platform
import plistlib
import socket
import struct
import time
import ssl
import shutil
import threading
import tempfile
import subprocess
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

import libarchive
import libarchive.extract
import libarchive.read
from zeroconf import IPVersion, ServiceInfo, Zeroconf

from .util import AirDropUtil

logger = logging.getLogger(__name__)


def _dvzip_decompress(data):
    """
    Inverse of the client's DVZip compressor: a sequence of
    [4-byte big-endian length][payload] records. When the top bit
    (0x80000000) of the length is set, the payload is stored raw
    (uncompressed, used by Apple senders for incompressible data);
    otherwise it is a zlib stream. The upload handler decodes the same
    format incrementally (_DVZipReader); this whole-buffer version is
    kept for tests and tooling.
    """
    out = io.BytesIO()
    offset = 0
    while offset < len(data):
        if offset + 4 > len(data):
            raise ValueError("Truncated DVZip record header")
        header = struct.unpack(">I", data[offset : offset + 4])[0]
        offset += 4
        length = header & 0x7FFFFFFF
        if offset + length > len(data):
            raise ValueError("Truncated DVZip record payload")
        segment = data[offset : offset + length]
        out.write(segment if header & 0x80000000 else zlib.decompress(segment))
        offset += length
    return out.getvalue()


class AirDropServer:
    """
    Announces an HTTPS AirDrop server in the local network via mDNS.
    """

    def __init__(self, config):
        self.config = config

        # Use IPv6
        self.serveraddress = ("::", self.config.port)
        self.ServerClass = HTTPServerV6
        self.ServerClass.allow_reuse_address = False

        self.ip_addr = AirDropUtil.get_ip_for_interface(
            self.config.interface, ipv6=True
        )
        if self.ip_addr is None:
            if self.config.interface == "awdl0":
                raise RuntimeError(
                    f"Interface {self.config.interface} does not have an IPv6 address. Make sure that `owl` is running."
                )
            else:
                raise RuntimeError(
                    f"Interface {self.config.interface} does not have an IPv6 address"
                )

        self.Handler = AirDropServerHandler
        self.Handler.config = self.config

        self.zeroconf = Zeroconf(
            interfaces=[str(self.ip_addr)],
            ip_version=IPVersion.V6Only,
            apple_p2p=platform.system() == "Darwin",
        )

        self.http_server = self._init_server()
        self.service_info = self._init_service()

    def _init_service(self):
        properties = self.get_properties()
        server = self.config.host_name + ".local."
        service_name = self.config.service_id + "._airdrop._tcp.local."
        info = ServiceInfo(
            "_airdrop._tcp.local.",
            service_name,
            port=self.config.port,
            properties=properties,
            server=server,
            addresses=[self.ip_addr.packed],
        )
        return info

    def start_service(self):
        logger.info(
            f"Announcing service: host {self.config.host_name}, address {self.ip_addr}, port {self.config.port}"
        )
        self.zeroconf.register_service(self.service_info)

    def _init_server(self):
        try:
            httpd = self.ServerClass(self.serveraddress, self.Handler)
        except OSError:
            # Address in use. Change port
            self.config.port = self.config.port + 1
            self.serveraddress = (self.serveraddress[0], self.config.port)
            httpd = self.ServerClass(self.serveraddress, self.Handler)

        # Adapt socket for awdl0
        if self.config.interface == "awdl0" and platform.system() == "Darwin":
            httpd.socket.setsockopt(socket.SOL_SOCKET, 0x1104, 1)

        # TLS wraps each accepted connection in its own thread (see finish_request),
        # so a slow handshake never blocks accept().
        httpd.ssl_context = self.config.get_ssl_context()

        return httpd

    def start_server(self):
        logger.info("Starting HTTPS server")
        self.http_server.serve_forever()

    def stop(self):
        self.zeroconf.unregister_all_services()
        self.http_server.shutdown()

    def get_properties(self):
        properties = {b"flags": str(self.config.flags).encode("utf-8")}
        return properties


class HTTPServerV6(ThreadingMixIn, HTTPServer):
    # threaded, per-connection TLS, TCP_NODELAY, timing logs.
    # macOS gives each Discover attempt ~5 s in total; over AWDL one slow handshake
    # must not hold up the others.
    address_family = socket.AF_INET6
    daemon_threads = True
    request_queue_size = 32
    ssl_context = None

    def finish_request(self, request, client_address):
        t0 = time.monotonic()
        request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if self.ssl_context is not None:
            request.settimeout(15)
            try:
                request = self.ssl_context.wrap_socket(request, server_side=True)
            except (OSError, ssl.SSLError) as e:
                logger.info(f"TLS handshake from {client_address[0]} failed after {time.monotonic()-t0:.3f}s: {e}")
                return
            logger.info(f"TLS handshake from {client_address[0]} done in {time.monotonic()-t0:.3f}s ({request.version()}, {request.cipher()[0]})")
        try:
            self.RequestHandlerClass(request, client_address, self)
        finally:
            logger.info(f"connection from {client_address[0]} finished {time.monotonic()-t0:.3f}s after accept")
            try:
                request.close()
            except OSError:
                pass


# ── macOS-like receiving (ask/done hooks, ~/Downloads, unique names) ──
# AIRDROP_ASK_HOOK   executable; gets the transfer as JSON on stdin; exit 0 = accept, anything else = decline
# AIRDROP_DONE_HOOK  executable; gets {"sender", "paths", "urls"} as JSON on stdin after a transfer (not waited for)
# AIRDROP_DIR        where files land (default: current directory)
_TRANSFERS = {}  # TransferID -> (accepted_at, info), consumed by /Upload
_TRANSFER_TTL = 600
_EXTRACT_LOCK = threading.Lock()


def _upload_limit(info):
    """Most bytes an upload may hold: the sizes the Ask announced plus room for archive headers.

    None (no limit) when a folder is announced without a size."""
    files = info.get("files") or []
    if any(f["is_dir"] and not f["size"] for f in files):
        return None
    total = sum(f["size"] for f in files if isinstance(f["size"], int) and f["size"] > 0)
    return total + total // 10 + (16 << 20)


def _unique_path(directory, name):
    base, ext = os.path.splitext(name)
    candidate, n = os.path.join(directory, name), 2
    while os.path.lexists(candidate):
        candidate = os.path.join(directory, f"{base} {n}{ext}")
        n += 1
    return candidate


def _run_hook(var, payload, wait, timeout=120):
    hook = os.environ.get(var)
    if not hook:
        return True
    data = json.dumps(payload).encode("utf-8")
    try:
        if not wait:
            p = subprocess.Popen([hook], stdin=subprocess.PIPE, start_new_session=True)
            p.stdin.write(data)
            p.stdin.close()
            return True
        r = subprocess.run([hook], input=data, timeout=timeout)
        return r.returncode == 0
    except Exception as e:  # a broken hook must never take the server down; it counts as "decline"
        logger.warning(f"{var} failed: {e}")
        return False


class _HTTPChunkedReader(io.RawIOBase):
    """Raw stream over a chunked HTTP request body."""

    def __init__(self, rfile):
        super().__init__()
        self.rfile = rfile
        self.chunk = b""
        self.total = 0
        self.eof = False

    def readable(self):
        return True

    def readinto(self, buf):
        if not self.chunk and not self.eof:
            line = self.rfile.readline().strip()
            length = int(line.split(b";")[0], 16) if line else 0
            if length == 0:
                self.rfile.readline()  # CRLF after the terminal chunk
                self.eof = True
            else:
                self.chunk = self.rfile.read(length)
                self.rfile.readline()  # CRLF after each chunk
                if len(self.chunk) != length:
                    raise EOFError("truncated chunk")
        if not self.chunk:
            return 0
        length = min(len(self.chunk), len(buf))
        buf[:length] = self.chunk[:length]
        self.chunk = self.chunk[length:]
        self.total += length
        return length


class _LengthReader(io.RawIOBase):
    """Raw stream over a Content-Length request body."""

    def __init__(self, rfile, length):
        super().__init__()
        self.rfile = rfile
        self.remaining = length
        self.total = 0

    def readable(self):
        return True

    def readinto(self, buf):
        if self.remaining <= 0:
            return 0
        data = self.rfile.read(min(len(buf), self.remaining))
        if not data:
            raise EOFError("body shorter than Content-Length")
        buf[: len(data)] = data
        self.remaining -= len(data)
        self.total += len(data)
        return len(data)


class _DVZipReader(io.RawIOBase):
    """Streaming DVZip decoder (see _dvzip_decompress for the format). Yields the cpio
    archive record by record, so large uploads never sit in memory whole."""

    def __init__(self, raw):
        super().__init__()
        self.raw = io.BufferedReader(raw, 1 << 16)
        self.out = b""

    def _exact(self, n):
        data = self.raw.read(n)
        if data is None or len(data) != n:
            raise EOFError("truncated DVZip record payload")
        return data

    def readable(self):
        return True

    def readinto(self, buf):
        while not self.out:
            head = self.raw.read(4)
            if not head:
                return 0
            if len(head) != 4:
                raise EOFError("truncated DVZip record header")
            n = int.from_bytes(head, "big")
            seg = self._exact(n & 0x7FFFFFFF)
            self.out = seg if n & 0x80000000 else zlib.decompress(seg)
        length = min(len(self.out), len(buf))
        buf[:length] = self.out[:length]
        self.out = self.out[length:]
        return length


class _CpioEndTracker:
    """Follows a cpio stream (odc or newc) header by header and notices the TRAILER!!!
    entry. Apple senders sometimes hold back the final 0-length chunk of a chunked
    /Upload until they get the response, so the receiver must stop reading when the
    archive is complete instead of waiting for the end of the HTTP body."""

    def __init__(self):
        self.buf = b""
        self.skip = 0
        self.done = False
        self.unknown = False  # not odc or newc cpio: read to the end of the body
        self.gzip = None  # x-cpio bodies may be gzip'd (OpenDrop's client, older senders)
        self.started = False

    def feed(self, data):
        if not self.started and data:
            self.started = True
            if data[:2] == b"\x1f\x8b":
                self.gzip = zlib.decompressobj(wbits=31)
        if self.gzip is not None:
            try:
                data = self.gzip.decompress(data)
            except zlib.error:
                self.unknown = True
                return
        while data and not (self.done or self.unknown):
            if self.skip:
                n = min(self.skip, len(data))
                self.skip -= n
                data = data[n:]
                continue
            self.buf += data
            data = b""
            while not (self.done or self.unknown) and len(self.buf) >= 6:
                magic = self.buf[:6]
                if magic == b"070707":  # odc
                    hlen, npad = 76, lambda n: 0
                    if len(self.buf) < hlen:
                        return
                    namesize, filesize = int(self.buf[59:65], 8), int(self.buf[65:76], 8)
                    dpad = 0
                elif magic in (b"070701", b"070702"):  # newc / crc
                    hlen, npad = 110, lambda n: (4 - (110 + n) % 4) % 4
                    if len(self.buf) < hlen:
                        return
                    namesize, filesize = int(self.buf[94:102], 16), int(self.buf[54:62], 16)
                    dpad = (4 - filesize % 4) % 4
                else:
                    self.unknown = True
                    return
                head = hlen + namesize + npad(namesize)
                if len(self.buf) < head:
                    return
                if self.buf[hlen : hlen + namesize].rstrip(b"\0") == b"TRAILER!!!":
                    self.done = True
                    return
                rest = self.buf[head:]
                self.buf = b""
                self.skip = filesize + dpad
                if rest:
                    n = min(self.skip, len(rest))
                    self.skip -= n
                    self.buf = rest[n:]
                if self.skip:
                    return


class AirDropServerHandler(BaseHTTPRequestHandler):
    """
    Server which responds to AirDrop HTTP POST requests
    """

    protocol_version = "HTTP/1.1"
    config = None

    def _set_response(self, content_length):
        """
        Setting the default values for a successful response
        """
        self.send_response(200)
        self.send_header("Content-Length", content_length)
        self.end_headers()

    def do_HEAD(self):
        """
        Answer head requests
        """
        self.send_response(200)
        self.send_header("Content-type", "text/html")
        self.end_headers()

    def do_GET(self):
        """
        Answer get requests
        """
        logger.debug(f"GET request at {self.path}")
        body = "\n".encode("utf-8")
        self._set_response(len(body))
        self.wfile.write(body)

    def _read_body(self):
        # macOS sends /Discover and /Ask chunked, without Content-Length
        if self.headers.get("Content-Length") is not None:
            return self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            data = b""
            while True:
                line = self.rfile.readline().strip()
                length = int(line.split(b";")[0], 16) if line else 0
                if length == 0:
                    self.rfile.readline()  # trailing CRLF after the last chunk
                    break
                data += self.rfile.read(length)
                self.rfile.readline()
            return data
        return b""

    def handle_discover(self):
        post_data = self._read_body()

        AirDropUtil.write_debug(
            self.config, post_data, "receive_discover_request.plist"
        )

        # sample media capabilities as recorded from macOS 10.13.3
        media_capabilities = {
            "Version": 1,
            # don't advertise any codec/container support so we receive legacy file formats (JPEG instead of HEIF, etc.)
            # 'Codecs': {
            #     'hvc1': {
            #         'Profiles': {
            #             'VTPerProfileSupport': {
            #                 '1': {'VTMaxPlaybackLevel': 120},
            #                 '2': {'VTMaxPlaybackLevel': 120},
            #                 '3': {}
            #             },
            #             'VTSupportedProfiles': [1, 2, 3]
            #         }
            #     }
            # },
            # 'ContainerFormats': {
            #     'public.heif-standard': {
            #         'HeifSubtypes': ['public.avci', 'public.heic', 'public.heif']
            #     }
            # },
            # 'Vendor': {
            #     'com.apple': {
            #         'OSVersion': [10, 13, 3],
            #         'OSBuildVersion': '17D102',
            #         'LivePhotoFormatVersion': '1'
            #     }
            # }
        }
        media_capabilities_json = json.JSONEncoder().encode(media_capabilities)
        media_capabilities_binary = media_capabilities_json.encode("utf-8")
        discover_answer = {
            "ReceiverMediaCapabilities": media_capabilities_binary,
            "ReceiverComputerName": self.config.computer_name,
            "ReceiverModelName": self.config.computer_model,
        }
        if self.config.record_data:
            discover_answer["ReceiverRecordData"] = self.config.record_data

        discover_answer_binary = plistlib.dumps(
            discover_answer, fmt=plistlib.FMT_BINARY  # pylint: disable=no-member
        )

        AirDropUtil.write_debug(
            self.config, discover_answer_binary, "receive_discover_response.plist"
        )

        # Change to actual length
        self._set_response(len(discover_answer_binary))
        self.wfile.write(discover_answer_binary)
        logger.info(f"Discover answered to {self.client_address[0]} ({len(post_data)} bytes in, {len(discover_answer_binary)} bytes out)")

    def handle_ask(self):
        post_data = self._read_body()

        AirDropUtil.write_debug(self.config, post_data, "receive_ask_request.plist")

        try:
            ask = plistlib.loads(post_data)
        except Exception:
            ask = {}
        transfer_id = (ask.get("TransferID") or {}).get("id") if isinstance(ask.get("TransferID"), dict) else ask.get("TransferID")
        info = {
            "transfer_id": transfer_id,
            "sender": ask.get("SenderComputerName") or "Someone",
            "sender_model": ask.get("SenderModelName") or "",
            "files": [
                {"name": f.get("FileName", ""), "size": f.get("FileSize", 0), "type": f.get("FileType", ""),
                 "is_dir": bool(f.get("FileIsDirectory"))}
                for f in ask.get("Files", []) if isinstance(f, dict)
            ],
            "urls": [u for u in ask.get("Items", []) if isinstance(u, str)],
            "icon": None,
        }
        icon = ask.get("FileIcon")
        if isinstance(icon, (bytes, bytearray)) and icon:
            fd, path = tempfile.mkstemp(prefix="airdrop-icon-", suffix=".jpg")
            with os.fdopen(fd, "wb") as fh:
                fh.write(icon)
            info["icon"] = path
        logger.info(f"Ask from {info['sender']}: {[f['name'] for f in info['files']] or info['urls']}")

        accepted = _run_hook("AIRDROP_ASK_HOOK", info, wait=True)
        if info["icon"]:
            try:
                os.remove(info["icon"])
            except OSError:
                pass
        if not accepted:
            logger.info("Declined")
            self.send_response(403)
            self.send_header("Content-Length", 0)
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            return
        if transfer_id:
            now = time.monotonic()
            for tid in [t for t, (ts, _) in list(_TRANSFERS.items()) if now - ts > _TRANSFER_TTL]:
                _TRANSFERS.pop(tid, None)  # accepted but never uploaded
            _TRANSFERS[transfer_id] = (now, info)
        if info["urls"] and not info["files"]:
            _run_hook("AIRDROP_DONE_HOOK", {"sender": info["sender"], "paths": [], "urls": info["urls"]}, wait=False)

        ask_response = {
            "ReceiverModelName": self.config.computer_model,
            "ReceiverComputerName": self.config.computer_name,
        }
        ask_resp_binary = plistlib.dumps(
            ask_response, fmt=plistlib.FMT_BINARY  # pylint: disable=no-member
        )

        AirDropUtil.write_debug(
            self.config, ask_resp_binary, "receive_ask_response.plist"
        )

        self._set_response(len(ask_resp_binary))
        self.wfile.write(ask_resp_binary)

    def handle_upload(self):
        content_type = self.headers.get("content-type", "").lower()
        if content_type not in ("application/x-dvzip", "application/x-cpio"):
            logger.warning(f"Unsupported content-type: {self.headers.get('content-type')}")
            self.send_response(406)  # Not Acceptable
            self.send_header("Content-Type", "application/x-cpio")
            self.send_header("Content-Length", 0)
            self.send_header("Connection", "close")
            self.end_headers()
            return

        # Only an upload that follows an accepted /Ask is taken, once, before it expires.
        accepted_at, info = _TRANSFERS.pop(self.headers.get("TransferID", ""), (None, None))
        if accepted_at is None or time.monotonic() - accepted_at > _TRANSFER_TTL:
            logger.warning(f"Upload from {self.client_address[0]} without an accepted Ask")
            self._send_empty(403)
            return
        limit = _upload_limit(info)

        # Apple senders stream the body chunked; OpenDrop's own client sends Content-Length.
        if self.headers.get("transfer-encoding", "").lower() == "chunked":
            reader = _HTTPChunkedReader(self.rfile)
        elif self.headers.get("Content-Length") is not None:
            reader = _LengthReader(self.rfile, int(self.headers["Content-Length"]))
        else:
            self._send_empty(411)  # Length Required
            return

        # If pipelining is not supported, 'Expect: 100-continue' is sent to which we need to respond
        if self.headers.get("expect", "").lower() == "100-continue":
            self.send_response(100)
            self.send_header("Content-Length", 0)
            self.end_headers()

        logger.info(f"Receiving file(s) ({content_type}) ...")
        start = time.time()
        source = _DVZipReader(reader) if content_type == "application/x-dvzip" else reader

        # The body is first spooled to a private staging dir, so concurrent uploads (say an
        # iPhone and a Mac at once) read their bodies in parallel. Only the extraction runs
        # under the lock, because libarchive extracts relative to the process-wide cwd.
        # (The 15 s socket timeout set in finish_request also bounds stalls mid-body.)
        with _EXTRACT_LOCK:
            dest = os.path.abspath(os.environ.get("AIRDROP_DIR") or os.getcwd())
            os.makedirs(dest, exist_ok=True)
            staging = tempfile.mkdtemp(prefix=".airdrop-", dir=dest)
        error = None
        try:
            spool = os.path.join(staging, ".body")
            tracker = _CpioEndTracker()
            written = 0
            with open(spool, "wb") as fh:
                while not tracker.done:
                    data = source.read(1 << 16)
                    if not data:
                        break
                    written += len(data)
                    if limit is not None and written > limit:
                        raise ValueError(f"upload is larger than the {limit} bytes the Ask announced")
                    fh.write(data)
                    tracker.feed(data)
            os.mkdir(os.path.join(staging, "files"))
            with _EXTRACT_LOCK:
                old_cwd = os.getcwd()
                os.chdir(os.path.join(staging, "files"))
                try:
                    libarchive.extract.extract_file(
                        spool,
                        libarchive.extract.EXTRACT_SECURE_NODOTDOT
                        | libarchive.extract.EXTRACT_SECURE_SYMLINKS
                        | libarchive.extract.EXTRACT_SECURE_NOABSOLUTEPATHS,
                    )
                finally:
                    os.chdir(old_cwd)
        except Exception as e:  # truncated/corrupt archive, bad DVZip record, zlib error, short body ...
            error = e
        if error is not None:
            logger.warning(f"Failed to receive archive: {error}")
            shutil.rmtree(staging, ignore_errors=True)
            self._send_empty(500)
            return
        files_dir = os.path.join(staging, "files")

        # Drop macOS AppleDouble sidecars ("._name") at any depth, then move everything
        # into place with Finder-style names ("photo 2.jpg") instead of overwriting.
        for root, _dirs, files in os.walk(files_dir):
            for name in files:
                if name.startswith("._"):
                    os.remove(os.path.join(root, name))
        saved = []
        for name in sorted(os.listdir(files_dir)):
            target = _unique_path(dest, name)
            shutil.move(os.path.join(files_dir, name), target)
            saved.append(target)
        shutil.rmtree(staging, ignore_errors=True)
        logger.info(f"Saved: {saved}")
        _run_hook("AIRDROP_DONE_HOOK", {"sender": info.get("sender", "Someone"), "paths": saved, "urls": []}, wait=False)

        transferred = reader.total / 1024.0 / 1024.0
        speed = transferred / max(time.time() - start, 1e-6)
        logger.info(
            f"File(s) received (size {transferred:.02f} MB, speed {speed:.02f} MB/s)"
        )
        self._send_empty(200)
        self.wfile.flush()
        if tracker.done:
            # Read whatever the sender still sends (usually just the 0-length chunk) for a
            # moment, so closing the socket with unread data doesn't turn into a TCP RST.
            try:
                self.connection.settimeout(2)
                while reader.read(1 << 16):
                    pass
            except Exception:
                pass

    def _send_empty(self, code):
        self.send_response(code)
        self.send_header("Content-Length", 0)
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def do_POST(self):
        """
        Handle post requests
        """

        logger.debug(f"POST request at {self.path}")
        logger.debug(f"Headers\n{self.headers}")

        if self.path == "/Discover":
            self.handle_discover()
        elif self.path == "/Ask":
            self.handle_ask()
        elif self.path == "/Upload":
            self.handle_upload()
        else:
            logger.debug(f"POST request at {self.path}")
            self.send_response(400)
            self.send_header("Content-Length", 0)
            self.end_headers()

    def log_message(self, format, *args):
        # pylint: disable=redefined-builtin
        logger.debug(
            f"{self.client_address[0]} - - [{self.log_date_time_string()}] {format % args}"
        )
