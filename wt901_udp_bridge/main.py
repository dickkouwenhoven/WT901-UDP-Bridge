"""Listens for WT901 UDP frames, computes the bed's tilt angle, and
republishes it to MQTT — the "something bridges WT901 to MQTT" piece
the main bridge's config always assumed would exist (see that
project's README, "Open item: WT901EWiFi -> MQTT").

Deliberately standalone: no dependency on the bridge's own config or
package, configured entirely via environment variables, runnable on
its own schedule/host if that's ever useful. Publishes plain numeric
degree strings, matching what the bridge's `sensor_topic` consumer
already expects (angle_payload.parse_angle_payload accepts a bare
number or JSON).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Callable

import aiomqtt
from dotenv import load_dotenv

from wt901_udp_bridge.calibration import acceleration_to_tilt_angle
from wt901_udp_bridge.protocol import parse_frame

logger = logging.getLogger(__name__)


def _should_publish(
    new_tilt_deg: float,
    last_tilt_deg: float | None,
    *,
    min_change_deg: float,
    seconds_since_last_publish: float,
    heartbeat_seconds: float,
) -> bool:
    """Pure decision logic, separated from the actual publish call so
    it's testable without MQTT/asyncio at all.

    Publishes on the first-ever reading, on a big-enough change, or
    periodically regardless (a heartbeat) so a stuck/silent feed is
    still visible in HA rather than just going stale forever.
    """
    if last_tilt_deg is None:
        return True
    if abs(new_tilt_deg - last_tilt_deg) >= min_change_deg:
        return True
    return seconds_since_last_publish >= heartbeat_seconds


class _UdpProtocol(asyncio.DatagramProtocol):
    def __init__(self, on_datagram: Callable[[bytes], None]) -> None:
        self._on_datagram = on_datagram

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self._on_datagram(data)


class Wt901UdpToMqttBridge:
    def __init__(
        self,
        *,
        listen_host: str,
        listen_port: int,
        # flat_reference_deg: float,
        mqtt_host: str,
        mqtt_port: int,
        mqtt_topic: str,
        mqtt_username: str | None = None,
        mqtt_password: str | None = None,
        min_change_deg: float = 0.2,
        heartbeat_seconds: float = 30.0,
        flat_accel_x_g: float = 0.0,
        flat_accel_y_g: float = 0.0,
        flat_accel_z_g: float =0.0,
    ) -> None:
        self._listen_host = listen_host
        self._listen_port = listen_port
        # self._flat_reference_deg = flat_reference_deg
        self._mqtt_host = mqtt_host
        self._mqtt_port = mqtt_port
        self._mqtt_topic = mqtt_topic
        self._mqtt_username = mqtt_username
        self._mqtt_password = mqtt_password
        self._min_change_deg = min_change_deg
        self._heartbeat_seconds = heartbeat_seconds
        self._flat_accel_x_g = flat_accel_x_g
        self._flat_accel_y_g = flat_accel_y_g
        self._flat_accel_z_g = flat_accel_z_g

        self._mqtt_client: aiomqtt.Client | None = None
        self._transport: asyncio.DatagramTransport | None = None
        self._pending_tasks: set[asyncio.Task[None]] = set()
        self._last_published_tilt_deg: float | None = None
        self._last_published_at: float = 0.0

    async def run_forever(self) -> None:
        async with aiomqtt.Client(
            hostname=self._mqtt_host,
            port=self._mqtt_port,
            username=self._mqtt_username,
            password=self._mqtt_password,
        ) as mqtt_client:
            self._mqtt_client = mqtt_client

            logger.info("Connected to MQTT broker")

            await self._start_listening()
            try:
                await asyncio.Event().wait()  # run until canceled
            finally:
                await self.stop()

    async def _start_listening(self) -> None:
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(
            lambda: _UdpProtocol(self._handle_datagram),
            local_addr=(self._listen_host, self._listen_port),
        )
        self._transport = transport
        logger.info(
            "Listening for WT901 UDP frames on %s:%d, publishing to MQTT topic %r",
            self._listen_host, self._listen_port, self._mqtt_topic,
        )

    async def stop(self) -> None:
        if self._transport is not None:
            self._transport.close()
            self._transport = None
        for task in list(self._pending_tasks):
            task.cancel()

    def _handle_datagram(self, data: bytes) -> None:
        logger.info(
            "Received WT901 UDP packet: %d bytes",
            len(data),
        )

        frame = parse_frame(data)

        if frame is None:
            logger.warning(
                "Could not parse WT901WIFI frame"
            )
            return

        logger.info(
            "WT901 angles: roll=%.2f°, pitch=%.2f°, yaw=%.2f°",
            frame.angle.roll_deg,
            frame.angle.pitch_deg,
            frame.angle.yaw_deg,
        )

        logger.info(
            "WT901 acceleration: X=%.3f g, Y=%.3f g, Z=%.3f g",
            frame.acceleration.x_g,
            frame.acceleration.y_g,
            frame.acceleration.z_g,
        )

        try:
            tilt_deg = acceleration_to_tilt_angle(
                x_g= frame.acceleration.x_g,
                y_g= frame.acceleration.y_g,
                z_g= frame.acceleration.z_g,
                flat_x_g=self._flat_accel_x_g,
                flat_y_g=self._flat_accel_y_g,
                flat_z_g=self._flat_accel_z_g,
            )
        except ValueError as exc:
            # A zero-length acceleration vector means either the flat
            # calibration was never set (all-zero defaults) or this
            # particular reading is bad — either way, don't crash the
            # UDP callback over it, just skip this one reading.
            logger.warning("Could not calculate tilt for this reading: %s", exc)
            return

        logger.info(
            "Calculated bed tilt: %.2f°",
            tilt_deg,
        )

        task = asyncio.create_task(self._maybe_publish(tilt_deg))
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)

    async def _maybe_publish(self, tilt_deg: float) -> None:
        now = time.monotonic()
        if not _should_publish(
            tilt_deg,
            self._last_published_tilt_deg,
            min_change_deg=self._min_change_deg,
            seconds_since_last_publish=now - self._last_published_at,
            heartbeat_seconds=self._heartbeat_seconds,
        ):
            logger.info(
                "Not publishing tilt %.2f° (change below %.2f°)",
                tilt_deg,
                self._min_change_deg,
            )
            return

        assert self._mqtt_client is not None
        await self._mqtt_client.publish(self._mqtt_topic, f"{tilt_deg:.2f}")
        self._last_published_tilt_deg = tilt_deg
        self._last_published_at = now

        logger.info(
            "Published tilt %.2f° to MQTT topic %r",
            tilt_deg,
            self._mqtt_topic,
        )

def _bridge_from_env() -> Wt901UdpToMqttBridge:
    return Wt901UdpToMqttBridge(
        listen_host=os.environ.get("WT901_UDP_LISTEN_HOST", "0.0.0.0"),  # noqa: S104
        listen_port=int(os.environ.get("WT901_UDP_LISTEN_PORT", "1399")),
        # flat_reference_deg=float(os.environ.get("WT901_FLAT_REFERENCE_DEG", "177.82")),
        mqtt_host=os.environ["WT901_MQTT_HOST"],
        mqtt_port=int(os.environ.get("WT901_MQTT_PORT", "1883")),
        mqtt_topic=os.environ["WT901_MQTT_TOPIC"],
        mqtt_username=os.environ.get("WT901_MQTT_USERNAME"),
        mqtt_password=os.environ.get("WT901_MQTT_PASSWORD"),
        min_change_deg=float(os.environ.get("WT901_MIN_CHANGE_DEG", "0.2")),
        heartbeat_seconds=float(os.environ.get("WT901_HEARTBEAT_SECONDS", "30")),
        flat_accel_x_g=   float(os.environ.get("WT901_FLAT_ACCEL_X_G", "0.0")),
        flat_accel_y_g=float(os.environ.get("WT901_FLAT_ACCEL_Y_G", "0.0")),
        flat_accel_z_g=float(os.environ.get("WT901_FLAT_ACCEL_Z_G", "0.0")),
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    load_dotenv()
    bridge = _bridge_from_env()
    asyncio.run(bridge.run_forever())


if __name__ == "__main__":
    main()
