from __future__ import annotations

import struct

import pytest

from wt901_udp_bridge.protocol import (
    Acceleration,
    AnglePacket,
    Gyro,
    SensorFrame,
    parse_frame,
)


def _accel_raw(g: float) -> int:
    return int(g / 16.0 * 32768)


def _gyro_raw(deg_s: float) -> int:
    return int(deg_s / 2000.0 * 32768)


def _angle_raw(deg: float) -> int:
    return int(deg / 180.0 * 32768)


def _build_frame(
    *,
    device_id: bytes = b"DEV12345",
    timestamp: bytes = b"\x00" * 8,
    accel: tuple[int, int, int] = (0, 0, 0),
    gyro: tuple[int, int, int] = (0, 0, 0),
    mag: tuple[int, int, int] = (0, 0, 0),
    angle: tuple[int, int, int] = (0, 0, 0),
    temperature_raw: int = 2500,
    battery_raw: int = 100,
    rssi_raw: int = -50,
    firmware_raw: int = 1,
    header: bytes = b"WT55",
    footer: bytes = b"\r\n",
) -> bytes:
    assert len(device_id) == 8
    assert len(timestamp) == 8
    frame = b"".join(
        [
            header,
            device_id,
            timestamp,
            struct.pack("<hhh", *accel),
            struct.pack("<hhh", *gyro),
            struct.pack("<hhh", *mag),
            struct.pack("<hhh", *angle),
            struct.pack("<h", temperature_raw),
            struct.pack("<h", battery_raw),
            struct.pack("<h", rssi_raw),
            struct.pack("<h", firmware_raw),
            footer,
        ]
    )
    assert len(frame) == 54
    return frame


def test_parse_frame_decodes_a_valid_frame() -> None:
    frame = _build_frame(
        device_id=b"ABCDEFGH",
        accel=(_accel_raw(1.0), _accel_raw(-0.5), _accel_raw(0.25)),
        gyro=(_gyro_raw(10.0), _gyro_raw(-20.0), _gyro_raw(30.0)),
        angle=(_angle_raw(5.0), _angle_raw(-10.0), _angle_raw(90.0)),
        temperature_raw=2550,
        battery_raw=85,
        rssi_raw=-60,
        firmware_raw=42,
    )

    parsed = parse_frame(frame)

    assert isinstance(parsed, SensorFrame)
    assert parsed.device_id == "ABCDEFGH"

    assert isinstance(parsed.acceleration, Acceleration)
    assert parsed.acceleration.x_g == pytest.approx(1.0, abs=0.001)
    assert parsed.acceleration.y_g == pytest.approx(-0.5, abs=0.001)
    assert parsed.acceleration.z_g == pytest.approx(0.25, abs=0.001)

    assert isinstance(parsed.gyro, Gyro)
    assert parsed.gyro.x_deg_s == pytest.approx(10.0, abs=0.1)
    assert parsed.gyro.y_deg_s == pytest.approx(-20.0, abs=0.1)
    assert parsed.gyro.z_deg_s == pytest.approx(30.0, abs=0.1)

    assert isinstance(parsed.angle, AnglePacket)
    assert parsed.angle.roll_deg == pytest.approx(5.0, abs=0.01)
    assert parsed.angle.pitch_deg == pytest.approx(-10.0, abs=0.01)
    assert parsed.angle.yaw_deg == pytest.approx(90.0, abs=0.01)

    assert parsed.temperature_c == pytest.approx(25.5)
    assert parsed.battery_raw == 85
    assert parsed.rssi_raw == -60
    assert parsed.firmware_raw == 42


def test_parse_frame_returns_none_for_wrong_length() -> None:
    frame = _build_frame()
    assert parse_frame(frame[:-1]) is None
    assert parse_frame(frame + b"\x00") is None


def test_parse_frame_returns_none_for_wrong_header() -> None:
    assert parse_frame(_build_frame(header=b"XXXX")) is None


def test_parse_frame_returns_none_for_wrong_footer() -> None:
    assert parse_frame(_build_frame(footer=b"XX")) is None


def test_parse_frame_handles_non_ascii_device_id_without_raising() -> None:
    frame = _build_frame(device_id=bytes([0xFF, 0xFE, 0xFD, 0xFC, 0x41, 0x42, 0x43, 0x44]))

    parsed = parse_frame(frame)

    assert parsed is not None
    assert isinstance(parsed.device_id, str)


def test_parse_frame_decodes_negative_values_correctly() -> None:
    frame = _build_frame(
        accel=(_accel_raw(-2.0), 0, 0),
        angle=(0, 0, _angle_raw(-179.0)),
    )

    parsed = parse_frame(frame)

    assert parsed is not None
    assert parsed.acceleration.x_g == pytest.approx(-2.0, abs=0.001)
    assert parsed.angle.yaw_deg == pytest.approx(-179.0, abs=0.01)
