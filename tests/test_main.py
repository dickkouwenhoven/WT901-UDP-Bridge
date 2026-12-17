from __future__ import annotations

import asyncio
import struct
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# noinspection protected-member
from wt901_udp_bridge.main import (
    Wt901UdpToMqttBridge,
    _bridge_from_env,
    _should_publish,
)


def _accel_raw(g: float) -> int:
    return int(g / 16.0 * 32768)


def _build_frame(*, accel: tuple[int, int, int] = (0, 0, 0)) -> bytes:
    frame = b"".join(
        [
            b"WT55",
            b"DEV12345",
            b"\x00" * 8,
            struct.pack("<hhh", *accel),
            struct.pack("<hhh", 0, 0, 0),
            struct.pack("<hhh", 0, 0, 0),
            struct.pack("<hhh", 0, 0, 0),
            struct.pack("<h", 2500),
            struct.pack("<h", 100),
            struct.pack("<h", -50),
            struct.pack("<h", 1),
            b"\r\n",
        ]
    )
    assert len(frame) == 54
    return frame


def _make_bridge(
    *,
    mqtt_topic: str = "test/topic",
    min_change_deg: float = 0.2,
    heartbeat_seconds: float = 30.0,
    flat_accel: tuple[float, float, float] = (0.0, 0.0, 1.0),
) -> Wt901UdpToMqttBridge:
    return Wt901UdpToMqttBridge(
        listen_host="127.0.0.1",
        listen_port=0,
        mqtt_host="localhost",
        mqtt_port=1883,
        mqtt_topic=mqtt_topic,
        min_change_deg=min_change_deg,
        heartbeat_seconds=heartbeat_seconds,
        flat_accel_x_g=flat_accel[0],
        flat_accel_y_g=flat_accel[1],
        flat_accel_z_g=flat_accel[2],
    )


def test_should_publish_true_on_first_reading() -> None:
    assert _should_publish(
        10.0,
        None,
        min_change_deg=0.2,
        seconds_since_last_publish=0.0,
        heartbeat_seconds=30.0,
    )


def test_should_publish_true_on_big_enough_change() -> None:
    assert _should_publish(
        10.5,
        10.0,
        min_change_deg=0.2,
        seconds_since_last_publish=0.0,
        heartbeat_seconds=30.0,
    )


def test_should_publish_false_on_tiny_change() -> None:
    assert not _should_publish(
        10.05,
        10.0,
        min_change_deg=0.2,
        seconds_since_last_publish=1.0,
        heartbeat_seconds=30.0,
    )


def test_should_publish_true_when_heartbeat_due() -> None:
    assert _should_publish(
        10.0,
        10.0,
        min_change_deg=0.2,
        seconds_since_last_publish=31.0,
        heartbeat_seconds=30.0,
    )


async def test_maybe_publish_publishes_first_reading() -> None:
    bridge = _make_bridge()
    client = AsyncMock()
    bridge._mqtt_client = client

    with patch("wt901_udp_bridge.main.time.monotonic", return_value=100.0):
        await bridge._maybe_publish(45.0)

    client.publish.assert_awaited_once_with("test/topic", "45.00")
    assert bridge._last_published_tilt_deg == 45.0
    assert bridge._last_published_at == 100.0


async def test_maybe_publish_skips_small_change() -> None:
    bridge = _make_bridge(min_change_deg=5.0)
    client = AsyncMock()
    bridge._mqtt_client = client
    bridge._last_published_tilt_deg = 45.0
    bridge._last_published_at = 100.0

    with patch("wt901_udp_bridge.main.time.monotonic", return_value=101.0):
        await bridge._maybe_publish(45.1)

    client.publish.assert_not_awaited()


async def test_maybe_publish_publishes_when_heartbeat_due() -> None:
    bridge = _make_bridge(heartbeat_seconds=30.0)
    client = AsyncMock()
    bridge._mqtt_client = client
    bridge._last_published_tilt_deg = 45.0
    bridge._last_published_at = 100.0

    with patch("wt901_udp_bridge.main.time.monotonic", return_value=131.0):
        await bridge._maybe_publish(45.0)

    client.publish.assert_awaited_once_with("test/topic", "45.00")


def test_handle_datagram_ignores_invalid_frame() -> None:
    bridge = _make_bridge()
    bridge._handle_datagram(b"invalid")
    assert not bridge._pending_tasks


def test_handle_datagram_handles_zero_length_calibration() -> None:
    bridge = _make_bridge(flat_accel=(0.0, 0.0, 0.0))
    bridge._handle_datagram(_build_frame(accel=(0, 0, _accel_raw(1.0))))
    assert not bridge._pending_tasks


async def test_handle_datagram_processes_valid_frame() -> None:
    bridge = _make_bridge()
    publish_mock = AsyncMock()

    with patch.object(bridge, "_maybe_publish", publish_mock):
        bridge._handle_datagram(
            _build_frame(
                accel=(
                    _accel_raw(1.0),
                    _accel_raw(0.0),
                    _accel_raw(1.0),
                )
            )
        )

        assert len(bridge._pending_tasks) == 1

        await asyncio.gather(*bridge._pending_tasks)

    publish_mock.assert_awaited_once()


async def test_stop_closes_transport_and_cancels_tasks() -> None:
    bridge = _make_bridge()

    transport = MagicMock()
    bridge._transport = transport

    async def never_completes() -> None:
        await asyncio.sleep(100)

    task = asyncio.create_task(never_completes())
    bridge._pending_tasks.add(task)

    await bridge.stop()

    transport.close.assert_called_once()
    assert bridge._transport is None

    with pytest.raises(asyncio.CancelledError):
        await task


async def test_stop_without_transport() -> None:
    bridge = _make_bridge()
    await bridge.stop()
    assert bridge._transport is None


async def test_start_listening() -> None:
    bridge = _make_bridge()
    transport = MagicMock()

    loop = asyncio.get_running_loop()

    with patch.object(
        loop,
        "create_datagram_endpoint",
        new=AsyncMock(return_value=(transport, MagicMock())),
    ) as create_endpoint:
        await bridge._start_listening()

    assert bridge._transport is transport
    create_endpoint.assert_awaited_once()


async def test_run_forever_connects_and_stops() -> None:
    bridge = _make_bridge()
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)

    with (
        patch("wt901_udp_bridge.main.aiomqtt.Client", return_value=client),
        patch.object(bridge, "_start_listening", new=AsyncMock()),
        patch.object(bridge, "stop", new=AsyncMock()) as stop,
        patch("wt901_udp_bridge.main.asyncio.Event") as event,
    ):
        event.return_value.wait = AsyncMock(side_effect=asyncio.CancelledError)

        with pytest.raises(asyncio.CancelledError):
            await bridge.run_forever()

    assert bridge._mqtt_client is client
    stop.assert_awaited_once()


def test_bridge_from_env_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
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


def test_main() -> None:
    calls = {"dotenv": 0, "bridge": 0}

    class FakeBridge:
        @staticmethod
        async def run_forever() -> None:
            calls["bridge"] += 1

    def fake_load_dotenv() -> None:
        calls["dotenv"] += 1

    with (
        patch("wt901_udp_bridge.main.load_dotenv", fake_load_dotenv),
        patch("wt901_udp_bridge.main._bridge_from_env", FakeBridge),
        patch(
            "wt901_udp_bridge.main.asyncio.run",
            side_effect=lambda coro: asyncio.Runner().run(coro),
        ),
    ):
        from wt901_udp_bridge.main import main

        main()

    assert calls == {"dotenv": 1, "bridge": 1}


def test_main_module_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    import runpy
    from unittest.mock import patch

    monkeypatch.setenv("WT901_MQTT_HOST", "localhost")
    monkeypatch.setenv("WT901_MQTT_TOPIC", "test/topic")

    with (
        patch("dotenv.load_dotenv") as mock_load_dotenv,
        patch("asyncio.run") as mock_asyncio_run,
    ):
        runpy.run_path(
            "wt901_udp_bridge/main.py",
            run_name="__main__",
        )

    mock_load_dotenv.assert_called_once()
    mock_asyncio_run.assert_called_once()

    # Sluit de coroutine omdat asyncio.run hier gemockt is.
    coroutine = mock_asyncio_run.call_args.args[0]
    coroutine.close()
