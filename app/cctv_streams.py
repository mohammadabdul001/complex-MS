"""Backend boundary for a future private MediaMTX connection.

No stream URLs are built or returned until actual hardware and MediaMTX are
configured. This module intentionally does not open public feeds or proxy video.
"""

from flask import current_app


class MediaMTXProvider:
    """Configuration boundary for a future server-to-server MediaMTX adapter."""

    @property
    def enabled(self):
        return bool(current_app.config.get("MEDIAMTX_ENABLED"))

    def get_camera_state(self, _camera_id):
        # Camera state must come from a real authenticated provider integration.
        # Until then the app deliberately reports only the persisted setup state.
        return "NOT CONFIGURED"


def get_stream_provider():
    """Return the provider boundary without exposing provider credentials."""
    return MediaMTXProvider()
