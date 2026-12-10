import os
import struct
import zlib

import pytest

from opendrop.client import _dvzip_compress
from opendrop.config import AirDropConfig
from opendrop.server import AirDropServer, _dvzip_decompress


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
