"""Parser for WT901WIFI 54-byte UDP streaming frames."""

from __future__ import annotations

import struct
from dataclasses import dataclass

FRAME_LENGTH = 54
FRAME_HEADER = b"WT55"
FRAME_FOOTER = b"\r\n"

_INT16_MAX = 32768.0
_ACCEL_RANGE_G = 16.0
_GYRO_RANGE_DEG_S = 2000.0
_ANGLE_RANGE_DEG = 180.0


@dataclass(frozen=True, slots=True)
class Acceleration:
    x_g: float
    y_g: float
    z_g: float


@dataclass(frozen=True, slots=True)
class Gyro:
    x_deg_s: float
    y_deg_s: float
    z_deg_s: float


@dataclass(frozen=True, slots=True)
class AnglePacket:
    roll_deg: float
    pitch_deg: float
    yaw_deg: float


@dataclass(frozen=True, slots=True)
class SensorFrame:
    device_id: str
    acceleration: Acceleration
    gyro: Gyro
    angle: AnglePacket
    temperature_c: float
    battery_raw: int
    rssi_raw: int
    firmware_raw: int


def _int16(data: bytes, offset: int) -> int:
    """Read one little-endian signed 16-bit integer."""
    value: int = struct.unpack_from("<h", data, offset)[0]
    return value


def parse_frame(data: bytes) -> SensorFrame | None:
    """Parse one 54-byte WT901WIFI UDP frame.

    WT901WIFI frame:

        0-3    WT55 header
        4-11   device ID
        12-19  timestamp
        20-25  acceleration X/Y/Z
        26-31  gyro X/Y/Z
        32-37  magnetometer X/Y/Z
        38-43  roll/pitch/yaw
        44-45  temperature
        46-47  battery
        48-49  RSSI
        50-51  firmware
        52-53  CR/LF
    """

    if len(data) != FRAME_LENGTH:
        return None

    if data[0:4] != FRAME_HEADER:
        return None

    if data[52:54] != FRAME_FOOTER:
        return None

    device_id = data[4:12].decode("ascii", errors="replace")

    # Acceleration: bytes 20-25
    acc_x = _int16(data, 20) / _INT16_MAX * _ACCEL_RANGE_G
    acc_y = _int16(data, 22) / _INT16_MAX * _ACCEL_RANGE_G
    acc_z = _int16(data, 24) / _INT16_MAX * _ACCEL_RANGE_G

    acceleration = Acceleration(
        x_g=acc_x,
        y_g=acc_y,
        z_g=acc_z,
    )

    # Gyroscope: bytes 26-31
    gyro_x = _int16(data, 26) / _INT16_MAX * _GYRO_RANGE_DEG_S
    gyro_y = _int16(data, 28) / _INT16_MAX * _GYRO_RANGE_DEG_S
    gyro_z = _int16(data, 30) / _INT16_MAX * _GYRO_RANGE_DEG_S

    gyro = Gyro(
        x_deg_s=gyro_x,
        y_deg_s=gyro_y,
        z_deg_s=gyro_z,
    )

    # Euler angles: bytes 38-43
    roll = _int16(data, 38) / _INT16_MAX * _ANGLE_RANGE_DEG
    pitch = _int16(data, 40) / _INT16_MAX * _ANGLE_RANGE_DEG
    yaw = _int16(data, 42) / _INT16_MAX * _ANGLE_RANGE_DEG

    angle = AnglePacket(
        roll_deg=roll,
        pitch_deg=pitch,
        yaw_deg=yaw,
    )

    temperature_c = _int16(data, 44) / 100.0
    battery_raw = _int16(data, 46)
    rssi_raw = _int16(data, 48)
    firmware_raw = _int16(data, 50)

    return SensorFrame(
        device_id=device_id,
        acceleration=acceleration,
        gyro=gyro,
        angle=angle,
        temperature_c=temperature_c,
        battery_raw=battery_raw,
        rssi_raw=rssi_raw,
        firmware_raw=firmware_raw,
    )
