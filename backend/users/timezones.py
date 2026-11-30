from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings


def zone_for(user):
    name = getattr(getattr(user, 'profile', None), 'timezone', '') or settings.TIME_ZONE
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(settings.TIME_ZONE)
