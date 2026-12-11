from datetime import timedelta


FRESHNESS_TIMEOUT = timedelta(minutes=5)


def is_available(last_measurement_at, now):
    return last_measurement_at is not None and now - last_measurement_at < FRESHNESS_TIMEOUT
