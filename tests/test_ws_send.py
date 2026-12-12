from __future__ import annotations

import struct

from cotutorial.ws import send_masked


class FakeSocket:
    def __init__(self) -> None:
        self.data = b""

    def sendall(self, payload: bytes) -> None:
        self.data += payload


def _decode_client_frame(data: bytes) -> tuple[int, str]:
    first, second = data[0], data[1]
    assert first & 0x0F == 0x1
    assert second & 0x80 == 0x80
    length = second & 0x7F
    offset = 2
    if length == 126:
        length = struct.unpack("!H", data[offset:offset + 2])[0]
        offset += 2
    elif length == 127:
        length = struct.unpack("!Q", data[offset:offset + 8])[0]
        offset += 8
    mask = data[offset:offset + 4]
    offset += 4
    payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(data[offset:offset + length]))
    return length, payload.decode("utf-8")


def test_short_medium_and_large_frames_roundtrip():
    for text in ("hi", "x" * 200, "y" * 70000, "zażółć"):
        sock = FakeSocket()
        send_masked(sock, text)
        length, decoded = _decode_client_frame(sock.data)
        assert length == len(text.encode("utf-8"))
        assert decoded == text
