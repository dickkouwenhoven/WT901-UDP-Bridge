from __future__ import annotations

import pytest

from wt901_udp_bridge.calibration import acceleration_to_tilt_angle


def test_same_direction_as_flat_gives_zero_tilt() -> None:
    tilt = acceleration_to_tilt_angle(0.0, 0.0, 1.0, flat_x_g=0.0, flat_y_g=0.0, flat_z_g=1.0)
    assert tilt == pytest.approx(0.0, abs=1e-6)


def test_same_direction_different_magnitude_still_gives_zero_tilt() -> None:
    """Tilt depends only on direction, not magnitude — a stronger (or
    weaker) gravity reading in the same direction is still "flat".
    """
    tilt = acceleration_to_tilt_angle(0.0, 0.0, 2.0, flat_x_g=0.0, flat_y_g=0.0, flat_z_g=1.0)
    assert tilt == pytest.approx(0.0, abs=1e-6)


def test_opposite_direction_gives_180_degrees() -> None:
    tilt = acceleration_to_tilt_angle(0.0, 0.0, -1.0, flat_x_g=0.0, flat_y_g=0.0, flat_z_g=1.0)
    assert tilt == pytest.approx(180.0, abs=1e-6)


def test_perpendicular_vectors_give_90_degrees() -> None:
    tilt = acceleration_to_tilt_angle(1.0, 0.0, 0.0, flat_x_g=0.0, flat_y_g=0.0, flat_z_g=1.0)
    assert tilt == pytest.approx(90.0, abs=1e-6)


def test_known_45_degree_angle() -> None:
    tilt = acceleration_to_tilt_angle(1.0, 0.0, 1.0, flat_x_g=0.0, flat_y_g=0.0, flat_z_g=1.0)
    assert tilt == pytest.approx(45.0, abs=1e-6)


def test_raises_on_zero_length_current_vector() -> None:
    with pytest.raises(ValueError, match="zero length"):
        acceleration_to_tilt_angle(0.0, 0.0, 0.0, flat_x_g=0.0, flat_y_g=0.0, flat_z_g=1.0)


def test_raises_on_zero_length_flat_vector() -> None:
    with pytest.raises(ValueError, match="zero length"):
        acceleration_to_tilt_angle(0.0, 0.0, 1.0, flat_x_g=0.0, flat_y_g=0.0, flat_z_g=0.0)
