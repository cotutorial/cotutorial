"""Minimal masked WebSocket text frame writer shared by CDP helpers."""

from __future__ import annotations

import os
import socket
import struct


def send_masked(sock: socket.socket, text: str) -> None:
    """Write one masked text frame (client-to-server) to *sock*."""
    raw = text.encode("utf-8")
    mask = os.urandom(4)
    header = bytearray([0x81])
    length = len(raw)
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    header.extend(mask)
    masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(raw))
    sock.sendall(bytes(header) + masked)
