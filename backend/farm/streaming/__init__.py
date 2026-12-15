"""Трансляция экранов: один захватчик кадров на устройство, много зрителей."""
from .frames import BOUNDARY, FrameSource, drop, is_live, mirror_status, mjpeg, note_action, screen_info, screen_refresh, snapshot, source, thumbnail

__all__ = ["BOUNDARY", "FrameSource", "source", "drop", "mjpeg", "is_live", "mirror_status", "note_action", "screen_info", "screen_refresh", "snapshot", "thumbnail"]
