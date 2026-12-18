"""Minimal encoder/decoder for the y-websocket wire protocol.

Every frame is binary: ``varuint(message type)`` followed by the payload.

* 0 sync       ``varuint(step) + varbytes(data)``; step 0 = state vector, 1 = reply with
               the missing update, 2 = incremental update.
* 1 awareness  ``varbytes(update)``; presence (names, cursors), never stored.
* 3 query awareness: asks every peer to resend its presence.
* 100 control  ``varstring(json)``; server -> client (seed / wait / empty / reset).
* 101 seed request: client -> server, sent when the shared document is still empty.
"""
from __future__ import annotations

import json

SYNC = 0
AWARENESS = 1
QUERY_AWARENESS = 3
CONTROL = 100
SEED_REQUEST = 101

SYNC_STEP1 = 0
SYNC_STEP2 = 1
SYNC_UPDATE = 2

EMPTY_STATE_VECTOR = b"\x00"
EMPTY_UPDATE = b"\x00\x00"


class ProtocolError(ValueError):
    pass


def write_var_uint(num: int) -> bytes:
    out = bytearray()
    while True:
        byte = num & 0x7F
        num >>= 7
        if num:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def write_var_bytes(data: bytes) -> bytes:
    return write_var_uint(len(data)) + data


class Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def var_uint(self) -> int:
        num = shift = 0
        while True:
            if self.pos >= len(self.data) or shift > 63:
                raise ProtocolError("truncated varuint")
            byte = self.data[self.pos]
            self.pos += 1
            num |= (byte & 0x7F) << shift
            shift += 7
            if byte < 0x80:
                return num

    def var_bytes(self) -> bytes:
        length = self.var_uint()
        end = self.pos + length
        if end > len(self.data):
            raise ProtocolError("truncated payload")
        chunk = self.data[self.pos:end]
        self.pos = end
        return chunk

    def var_string(self) -> str:
        return self.var_bytes().decode("utf-8")


def sync_message(step: int, data: bytes) -> bytes:
    return write_var_uint(SYNC) + write_var_uint(step) + write_var_bytes(data)


def control_message(payload: dict) -> bytes:
    return write_var_uint(CONTROL) + write_var_bytes(json.dumps(payload).encode("utf-8"))


def query_awareness_message() -> bytes:
    return write_var_uint(QUERY_AWARENESS)


def awareness_message(update: bytes) -> bytes:
    return write_var_uint(AWARENESS) + write_var_bytes(update)


def read_awareness_clocks(update: bytes) -> dict[int, tuple[int, bool]]:
    """Return {client id: (clock, is_removed)} for an awareness update."""
    reader = Reader(update)
    result = {}
    for _ in range(reader.var_uint()):
        client_id = reader.var_uint()
        clock = reader.var_uint()
        state = reader.var_string()
        result[client_id] = (clock, state == "null")
    return result


def awareness_removal(clients: dict[int, int]) -> bytes:
    """An awareness update that marks the given {client id: last clock} as gone."""
    out = bytearray(write_var_uint(len(clients)))
    for client_id, clock in clients.items():
        out += write_var_uint(client_id) + write_var_uint(clock + 1) + write_var_bytes(b"null")
    return bytes(out)
