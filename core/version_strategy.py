"""Order model versions using publication timestamps from model metadata."""
from datetime import datetime, timezone


def publication_order(versions):
    """Unknown publication dates follow dated versions, with stable ID tie breaks."""
    unique = {}
    for version in versions:
        if not isinstance(version, dict):
            continue
        ident = version.get("id")
        if isinstance(ident, int) and not isinstance(ident, bool) and ident > 0:
            unique.setdefault(ident, version)

    def date(version):
        value = version.get("publishedAt")
        if not isinstance(value, str):
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except (ValueError, OverflowError):
            return None

    dated = [(date(version), ident, version) for ident, version in unique.items()]
    dated.sort(key=lambda item: item[1])
    dated.sort(key=lambda item: (item[0] is not None, item[0] or datetime.min.replace(tzinfo=timezone.utc)), reverse=True)
    return [version for _, _, version in dated]
