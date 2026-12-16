"""wt901_udp_bridge — standalone WT901 UDP -> MQTT adapter.

Not part of the auping-connect-bridge package; a decoupled service
that republishes the WT901's angle onto MQTT, which the bridge then
consumes like any other sensor_topic (see that project's config.yaml
and sensor_feed.py).
"""

__version__ = "0.1.0"
