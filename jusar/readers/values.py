"""Value checks every reader shares: RFC 3339 times in UTC, and footprint geometry as canonical GeoJSON.

Each function takes the reader's error class, so a failure names the right reader.
"""

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Tuple

from ..geo import Area, GeometryError
from .common import ReaderError

_RFC3339 = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[Tt ](\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?([Zz]|[+-]\d{2}:\d{2})$")


def utc_instant(value: Any, where: str, field: str, error: type = ReaderError) -> str:
    """An RFC 3339 time as UTC, e.g. "2026-03-01T06:12:33.5+01:00" -> "2026-03-01T05:12:33.5Z".

    A time without an offset is rejected: a local time cannot be placed in UTC.
    """
    base, digits = _instant(value, where, field, error)
    return base.strftime("%Y-%m-%dT%H:%M:%S") + (f".{digits}" if digits else "") + "Z"


def instant_key(value: Any, where: str, field: str, error: type = ReaderError) -> Tuple[datetime, Decimal]:
    """A sort key for an RFC 3339 time, exact to any number of fractional-second digits."""
    base, digits = _instant(value, where, field, error)
    return base, Decimal("0." + (digits or "0"))


def _instant(value: Any, where: str, field: str, error: type) -> Tuple[datetime, str]:
    """(UTC time to the second, fractional-second digits without trailing zeros)."""
    if not isinstance(value, str):
        raise error(where, f"{field} must be an RFC 3339 string, got {value!r}")
    m = _RFC3339.match(value)
    if m is None:
        raise error(where, f"{field} is not an RFC 3339 time with an offset: {value!r}")
    year, month, day, hour, minute, second, fraction, offset = m.groups()
    try:
        base = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second), tzinfo=timezone.utc)
    except ValueError as exc:
        raise error(where, f"{field} is not a valid time: {value!r} ({exc})") from exc
    if offset not in ("Z", "z"):
        sign = 1 if offset[0] == "+" else -1
        base -= sign * timedelta(hours=int(offset[1:3]), minutes=int(offset[4:6]))
    return base, (fraction or "").rstrip("0")


def canonical_geometry(geometry: Any, where: str, error: type = ReaderError) -> str:
    """A WGS84 Polygon or MultiPolygon (GeoJSON dict, WKT text or jusar.geo.Area) as canonical GeoJSON text.

    See jusar.geo for what is checked.
    """
    if geometry is None or isinstance(geometry, (list, tuple, int, float)):
        raise error(where, f"geometry must be a GeoJSON object, got {geometry!r}")
    try:
        return Area.parse(geometry).text
    except GeometryError as exc:
        raise error(where, str(exc)) from exc
