from __future__ import annotations

import asyncio
import socket
import struct
from unittest.mock import patch

import aiomqtt
import pytest

# noinspection protected-member
from wt901_udp_bridge.main import Wt901UdpToMqttBridge, _bridge_from_env, _should_publish


def _accel_raw(g: float) -> int:
    return int(g / 16.0 * 32768)


def _build_frame(*, accel: tuple[int, int, int] = (0, 0, 0)) -> bytes:
    frame = b"".join(
        [
            b"WT55",
            b"DEV12345",
            b"\x00" * 8,
            struct.pack("<hhh", *accel),
            struct.pack("<hhh", 0, 0, 0),  # gyro
            struct.pack("<hhh", 0, 0, 0),  # mag
            struct.pack("<hhh", 0, 0, 0),  # angle
            struct.pack("<h", 2500),  # temperature
            struct.pack("<h", 100),  # battery
            struct.pack("<h", -50),  # rssi
            struct.pack("<h", 1),  # firmware
            b"\r\n",
        ]
    )
    assert len(frame) == 54
    return frame


def _make_bridge(
    *,
    mqtt_port: int = 1,
    mqtt_topic: str = "test/topic",
    min_change_deg: float = 0.2,
    heartbeat_seconds: float = 30.0,
) -> Wt901UdpToMqttBridge:
    return Wt901UdpToMqttBridge(
        listen_host="127.0.0.1",
        listen_port=0,
        mqtt_host="localhost",
        mqtt_port=mqtt_port,
        mqtt_topic=mqtt_topic,
        min_change_deg=min_change_deg,
        heartbeat_seconds=heartbeat_seconds,
    )


# --- _should_publish: pure logic -------------------------------------------


def test_should_publish_true_on_first_reading() -> None:
    assert _should_publish(
        10.0, None, min_change_deg=0.2, seconds_since_last_publish=0.0, heartbeat_seconds=30.0
    )


def test_should_publish_true_on_big_enough_change() -> None:
    assert _should_publish(
        10.5, 10.0, min_change_deg=0.2, seconds_since_last_publish=0.0, heartbeat_seconds=30.0
    )


def test_should_publish_false_on_tiny_change_within_heartbeat_window() -> None:
    assert not _should_publish(
        10.05, 10.0, min_change_deg=0.2, seconds_since_last_publish=1.0, heartbeat_seconds=30.0
    )


def test_should_publish_true_when_heartbeat_due_even_with_no_change() -> None:
    assert _should_publish(
        10.0, 10.0, min_change_deg=0.2, seconds_since_last_publish=31.0, heartbeat_seconds=30.0
    )


# --- _handle_datagram ------------------------------------------------------


def test_handle_datagram_ignores_unparseable_frame() -> None:
    bridge = _make_bridge()

    bridge._handle_datagram(b"not a valid frame")

    assert bridge._pending_tasks == set()


def test_handle_datagram_catches_zero_length_flat_vector() -> None:
    """The defaults (flat_accel_x/y/z_g all 0.0) are NOT a usable
    calibration — every real reading hits the zero-length-vector
    ValueError until WT901_FLAT_ACCEL_*_G are actually set. This
    confirms that case is caught and skipped, not left to crash the
    UDP callback.
    """
    bridge = _make_bridge()  # flat_accel_*_g all default to 0.0

    bridge._handle_datagram(_build_frame(accel=(0, 0, _accel_raw(1.0))))

    assert bridge._pending_tasks == set()


async def test_stop_cancels_pending_tasks() -> None:
    bridge = _make_bridge()

    async def never_completes() -> None:
        await asyncio.sleep(100)

    task = asyncio.create_task(never_completes())
    bridge._pending_tasks.add(task)

    await bridge.stop()

    with pytest.raises(asyncio.CancelledError):
        await task


async def test_maybe_publish_skips_when_change_is_too_small(mosquitto_broker: int) -> None:
    bridge = _make_bridge(
        mqtt_port=mosquitto_broker,
        mqtt_topic="test/skip",
        min_change_deg=5.0,
        heartbeat_seconds=9999,
    )
    async with aiomqtt.Client(hostname="localhost", port=mosquitto_broker) as client:
        bridge._mqtt_client = client

        await bridge._maybe_publish(10.0)
        first_published_at = bridge._last_published_at

        await bridge._maybe_publish(10.1)  # well within min_change_deg=5.0

        assert bridge._last_published_at == first_published_at


def test_bridge_from_env_reads_required_and_optional_vars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WT901_MQTT_HOST", "broker.example.com")
    monkeypatch.setenv("WT901_MQTT_TOPIC", "sensors/wt901/bed_b/back")
    monkeypatch.setenv("WT901_UDP_LISTEN_PORT", "9999")
    monkeypatch.setenv("WT901_FLAT_ACCEL_X_G", "0.01")
    monkeypatch.setenv("WT901_FLAT_ACCEL_Y_G", "-0.02")
    monkeypatch.setenv("WT901_FLAT_ACCEL_Z_G", "0.98")

    bridge = _bridge_from_env()

    assert bridge._mqtt_host == "broker.example.com"
    assert bridge._mqtt_topic == "sensors/wt901/bed_b/back"
    assert bridge._listen_port == 9999
    assert bridge._flat_accel_x_g == pytest.approx(0.01)
    assert bridge._flat_accel_y_g == pytest.approx(-0.02)
    assert bridge._flat_accel_z_g == pytest.approx(0.98)


# --- real end-to-end: real UDP socket -> real local Mosquitto broker -------


def _unused_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def test_end_to_end_udp_frame_to_mqtt_publish(mosquitto_broker: int) -> None:
    udp_port = _unused_udp_port()
    topic = "test/wt901/bed_b/back"

    # Flat calibration (0, 0, 1) g: sensor flat, gravity entirely on Z.
    # Reading (1, 0, 1) g is 45 degrees from flat.
    bridge = Wt901UdpToMqttBridge(
        listen_host="127.0.0.1",
        listen_port=udp_port,
        mqtt_host="localhost",
        mqtt_port=mosquitto_broker,
        mqtt_topic=topic,
        min_change_deg=0.01,
        heartbeat_seconds=9999,
        flat_accel_x_g=0.0,
        flat_accel_y_g=0.0,
        flat_accel_z_g=1.0,
    )
    run_task = asyncio.create_task(bridge.run_forever())
    try:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 3.0
        while bridge._transport is None and loop.time() < deadline:
            await asyncio.sleep(0.02)
        assert bridge._transport is not None

        async with aiomqtt.Client(hostname="localhost", port=mosquitto_broker) as subscriber:
            await subscriber.subscribe(topic)

            packet = _build_frame(accel=(_accel_raw(1.0), _accel_raw(0.0), _accel_raw(1.0)))
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_client:
                udp_client.sendto(packet, ("127.0.0.1", udp_port))

            message = await asyncio.wait_for(anext(aiter(subscriber.messages)), timeout=3.0)
            payload = message.payload
            assert isinstance(payload, bytes)
            assert float(payload.decode()) == pytest.approx(45.0, abs=0.5)
    finally:
        run_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run_task


def test_main() -> None:
    calls = {"dotenv": 0, "bridge": 0}

    class FakeBridge:
        @staticmethod
        async def run_forever() -> None:
            calls["bridge"] += 1

    def fake_load_dotenv() -> None:
        calls["dotenv"] += 1

    with (
        patch(
            "wt901_udp_bridge.main.load_dotenv",
            fake_load_dotenv,
        ),
        patch(
            "wt901_udp_bridge.main._bridge_from_env",
            FakeBridge,
        ),
    ):
        from wt901_udp_bridge.main import main

        main()

    assert calls == {"dotenv": 1, "bridge": 1}
