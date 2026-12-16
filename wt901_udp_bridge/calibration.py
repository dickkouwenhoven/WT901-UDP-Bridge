"""Converts a raw pitch reading into the bed's tilt angle.

Pure math, no protocol/network knowledge — kept separate so it's
trivial to test and to recalibrate without touching anything else.
"""

from __future__ import annotations

import math


def acceleration_to_tilt_angle(
    x_g: float,
    y_g: float,
    z_g: float,
    *,
    flat_x_g: float,
    flat_y_g: float,
    flat_z_g: float,
) -> float:
    """Calculate bed tilt relative to the calibrated flat position.

    Computes the angle between the current acceleration vector (which,
    at rest, points along gravity as seen by the sensor) and the
    calibrated "flat" vector — orientation-agnostic. Unlike a
    single-axis pitch reading, since it doesn't assume the sensor is
    mounted perfectly axis-aligned with the bed's hinge.
    """

    current_length = math.sqrt(
        x_g * x_g +
        y_g * y_g +
        z_g * z_g
    )

    flat_length = math.sqrt(
        flat_x_g * flat_x_g +
        flat_y_g * flat_y_g +
        flat_z_g * flat_z_g
    )

    if current_length == 0.0 or flat_length == 0.0:
        raise ValueError("Acceleration vector has zero length")

    dot_product = (
        x_g * flat_x_g +
        y_g * flat_y_g +
        z_g * flat_z_g
    )

    cosine = dot_product / (current_length * flat_length)

    # Protect against tiny floating-point errors.
    cosine = max(-1.0, min(1.0, cosine))

    return math.degrees(math.acos(cosine))
