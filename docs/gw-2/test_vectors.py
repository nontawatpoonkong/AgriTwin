"""Golden test vectors for docs/GW-2_LORA_PROTOCOL.md section 4.8.

Rebuilds every vector from its field values, recomputes CRC-16/CCITT-FALSE, the S2 MIC
(first 8 bytes of HMAC-SHA256) and key_fp, then compares them byte by byte with the
expected hex below and with the hex printed in the document.

Usage (from the repository root):
    python docs/gw-2/test_vectors.py [path/to/GW-2_LORA_PROTOCOL.md]

Standard library only. Exit code 0 means every check passed, 1 means at least one failed.

TEST_KEY is a published dummy key for these vectors. Never load it into a real node or Gateway.
"""
from __future__ import annotations

import hashlib
import hmac
import struct
import sys
from pathlib import Path

TEST_KEY = bytes(range(16))  # 00 01 02 .. 0F, dummy test key only
KEY_FP_LABEL = b"agritwin-key-fp-v1"

MAGIC = 0xA7
FRAME_VERSION = 1
TYPE_TELEMETRY = 0x1
TYPE_ACK = 0x2
FLAG_ACK_REQ = 0x01
FLAG_MIC = 0x04
CRC_LEN = 2
MIC_LEN = 8

# Field values shared by every vector (section 4.8)
NODE_ADDR = 0x0101
BOOT_ID = 7
SEQ = 1234
AGE_MS = 850
READINGS = [  # (code, struct format, raw value)
    (0x01, "<H", 412),   # soil_moisture 41.2 %
    (0x02, "<h", 274),   # soil_temperature 27.4 degC
    (0x03, "<h", 315),   # air_temperature 31.5 degC
    (0x04, "<H", 680),   # air_humidity 68.0 %RH
    (0x05, "<I", 124),   # rain_total 12.4 mm since boot
    (0x06, "<H", 21),    # wind_speed 2.1 m/s
    (0x40, "<H", 3920),  # battery_mv
]
ACK_STATUS = 0
ACK_GW_TIME = 1795316401  # 2026-11-22T03:00:01Z

EXPECTED = {
    "A": "A7 11 2C 01 01 01 07 00 00 00 D2 04 00 00 52 03 00 00 07 01 9C 01 02 12 01 03 3B 01 04 A8 02 05 7C 00 00 00 06 15 00 40 50 0F 3E BB",
    "B": "A7 11 2C 00 01 01 07 00 00 00 D2 04 00 00 52 03 00 00 07 01 9C 01 02 12 01 03 3B 01 04 A8 02 05 7C 00 00 00 06 15 00 40 50 0F 94 9D",
    "C": "A7 12 15 00 01 01 07 00 00 00 D2 04 00 00 00 B1 5A 02 6B 15 F4",
    "D": "3D D4 C7 FA 29 51 68 ED",
    "E": "A7 11 32 05 01 01 07 00 00 00 D2 04 00 00 52 03 00 00 07 01 9C 01 02 12 01 03 3B 01 04 A8 02 05 7C 00 00 00 06 15 00 40 50 0F 2C C6 77 43 2C 24 71 82",
    "F": "A7 12 1B 04 01 01 07 00 00 00 D2 04 00 00 00 B1 5A 02 6B 72 5B 74 D4 C8 9B 5F BF",
}


def crc16_ccitt_false(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def mic(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()[:MIC_LEN]


def key_fp(key: bytes) -> bytes:
    return hmac.new(key, KEY_FP_LABEL, hashlib.sha256).digest()[:8]


def header(frame_type: int, length: int, flags: int) -> bytes:
    return struct.pack("<BBBBHII", MAGIC, (FRAME_VERSION << 4) | frame_type, length, flags, NODE_ADDR, BOOT_ID, SEQ)


def readings() -> bytes:
    out = bytearray()
    for code, fmt, value in READINGS:
        out += bytes([code]) + struct.pack(fmt, value)
    return bytes(out)


TELEMETRY_BODY_LEN = 14 + 4 + 1 + len(readings())  # header + age_ms + count + readings
ACK_BODY_LEN = 14 + 1 + 4  # header + status + gw_time


def telemetry(flags: int) -> bytes:
    trailer = MIC_LEN if flags & FLAG_MIC else CRC_LEN
    body = header(TYPE_TELEMETRY, TELEMETRY_BODY_LEN + trailer, flags) + struct.pack("<IB", AGE_MS, len(READINGS)) + readings()
    return body + (mic(TEST_KEY, body) if flags & FLAG_MIC else struct.pack("<H", crc16_ccitt_false(body)))


def ack(flags: int) -> bytes:
    trailer = MIC_LEN if flags & FLAG_MIC else CRC_LEN
    body = header(TYPE_ACK, ACK_BODY_LEN + trailer, flags) + struct.pack("<BI", ACK_STATUS, ACK_GW_TIME)
    return body + (mic(TEST_KEY, body) if flags & FLAG_MIC else struct.pack("<H", crc16_ccitt_false(body)))


def hexstr(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data)


def main() -> int:
    doc_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "GW-2_LORA_PROTOCOL.md"
    results: list[tuple[str, bool]] = []

    def check(name: str, ok: bool) -> None:
        results.append((name, ok))
        print(("OK   " if ok else "FAIL ") + name)

    check("CRC-16/CCITT-FALSE of ASCII 123456789 = 0x29B1", crc16_ccitt_false(b"123456789") == 0x29B1)

    built = {
        "A": telemetry(FLAG_ACK_REQ),             # S0, asks for ACK (bench A1 tests)
        "B": telemetry(0x00),                     # S0, phase 1 (A0)
        "C": ack(0x00),                           # S0 ACK
        "D": key_fp(TEST_KEY),                    # key_fp of the dummy key
        "E": telemetry(FLAG_ACK_REQ | FLAG_MIC),  # S2, production (A1)
        "F": ack(FLAG_MIC),                       # S2 ACK
    }
    for name in ("A", "B", "C", "E", "F"):
        frame = built[name]
        check(f"{name}: len byte {frame[2]} equals frame length {len(frame)}", frame[2] == len(frame))
    for name in ("A", "B", "C"):
        frame = built[name]
        check(f"{name}: stored CRC matches CRC of bytes 0..{len(frame) - 3}",
              struct.unpack("<H", frame[-2:])[0] == crc16_ccitt_false(frame[:-2]))
    for name in ("E", "F"):
        frame = built[name]
        check(f"{name}: MIC matches HMAC-SHA256 of bytes 0..{len(frame) - 9}", frame[-MIC_LEN:] == mic(TEST_KEY, frame[:-MIC_LEN]))
    tampered = bytearray(built["E"][:-MIC_LEN])
    tampered[18] ^= 0x01  # flip one bit in count
    check("E: flipping one bit changes the MIC", mic(TEST_KEY, bytes(tampered)) != built["E"][-MIC_LEN:])
    for name, expected in EXPECTED.items():
        check(f"{name}: rebuilt bytes equal expected hex", hexstr(built[name]) == expected)

    if doc_path.is_file():
        text = " ".join(doc_path.read_text(encoding="utf-8").split())
        for name, expected in EXPECTED.items():
            check(f"{name}: hex appears in {doc_path.name}", expected in text)
    else:
        check(f"document found at {doc_path}", False)

    failed = [name for name, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
