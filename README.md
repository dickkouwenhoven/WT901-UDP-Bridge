# wt901-udp-bridge

Standalone adapter: listens for WT901WIFI UDP frames, computes the
bed's tilt angle, and republishes it to MQTT. This is the "something
bridges WT901 to MQTT" piece the main `auping-connect-bridge`
project's `sensor_topic` config assumes exists — see that project's
README, "WT901EWiFi → MQTT".

Deliberately standalone and decoupled: no dependency on the bridge's
own config or package, its own `pyproject.toml`, configured purely via
environment variables (optionally loaded from a `.env` file). Can run
on the same machine as the bridge (the common case) or elsewhere, as
long as it can reach both the sensor's UDP stream and the MQTT broker.

## Frame format

The WT901WIFI streams fixed 54-byte UDP frames (`WT55` header, `\r\n`
footer) carrying acceleration, gyro, magnetometer, Euler angles,
temperature, battery, RSSI and firmware. `protocol.py` parses these;
frames with the wrong length, header or footer are dropped.

## How tilt is calculated

Tilt is the angle between the current acceleration vector and a
calibrated **flat** acceleration vector (dot-product / `acos`). It
only depends on direction, so it works however the sensor happens to
be mounted — it doesn't assume the sensor is axis-aligned with the
bed's hinge, and it doesn't use the (magnetometer-dependent) yaw.

### ⚠️ You must set the flat calibration

`WT901_FLAT_ACCEL_X_G`, `_Y_G` and `_Z_G` default to `0.0`, which is
**not a usable calibration**: a zero-length reference vector makes
every reading fail with a logged warning ("Could not calculate tilt
for this reading") and nothing gets published.

To calibrate: put the bed section flat, run the bridge, and read the
`WT901 acceleration: X=… Y=… Z=…` log line. Use those three values.
Re-do this if the sensor is ever remounted.

## Configuration (environment variables or `.env`)

| Variable | Required | Default | Meaning |
|---|---|---|---|
| `WT901_MQTT_HOST` | yes | — | MQTT broker host |
| `WT901_MQTT_TOPIC` | yes | — | Topic to publish to — must match the bridge's `sensor_topic` for this motor |
| `WT901_FLAT_ACCEL_X_G` / `_Y_G` / `_Z_G` | **effectively yes** | `0.0` | Acceleration reading (in g) with the section flat — see above |
| `WT901_UDP_LISTEN_HOST` | no | `0.0.0.0` | Interface to listen on |
| `WT901_UDP_LISTEN_PORT` | no | `1399` | UDP port the sensor streams to |
| `WT901_MQTT_PORT` | no | `1883` | |
| `WT901_MQTT_USERNAME` / `WT901_MQTT_PASSWORD` | no | — | |
| `WT901_MIN_CHANGE_DEG` | no | `0.2` | Minimum tilt change before republishing |
| `WT901_HEARTBEAT_SECONDS` | no | `30` | Republish at least this often, even with no change |

See `.env.example`.

## Running

```bash
pip install -e ".[dev]"
cp .env.example .env   # then edit
python -m wt901_udp_bridge.main
```

Pairs with a motor entry in the bridge's `config.yaml`:

```yaml
- id: motor_2   # bed_b's back motor
  position_source: sensor
  sensor_topic: sensors/wt901/bed_b/back
  angle_closed_degrees: 0    # tilt reading with the back fully down
  angle_open_degrees: 60     # tilt reading with the back fully up
```

`angle_closed_degrees` / `angle_open_degrees` need your own measured
values: watch the published tilt at both physical extremes of the back
motor's travel and use those readings.

## Development

```bash
make check      # ruff + mypy (strict) + pytest
make coverage
```

Two tests run against a real local Mosquitto broker (UDP frame in,
MQTT message out); they're skipped, not failed, if `mosquitto` isn't
installed. Note `mosquitto` may live in `/usr/sbin`, which isn't
always on `PATH`.
