"""Routes package."""

from app.routes import health, mt5, scan, settings, signals, track_record

__all__ = ["health", "signals", "track_record", "scan", "mt5", "settings"]
