from datetime import timedelta
from sqlalchemy import func, or_, select
from common.models import Alert, Device, Measurement, Notification, User, UserDevice

from common.alert_text import format_alert

REPEAT_INTERVALS = tuple(timedelta(seconds=seconds) for seconds in (
    30 * 60, 90 * 60, 3 * 3600, 6 * 3600, 12 * 3600,
    24 * 3600, 3 * 86400, 7 * 86400, 14 * 86400, 30 * 86400,
))


def next_repeat_interval(repeat_count):
    return REPEAT_INTERVALS[min(repeat_count, len(REPEAT_INTERVALS) - 1)]

async def enqueue(session, device, alert, message, is_repeat=False):
    if await session.scalar(select(func.count(Device.id))) == 1:
        message = message.replace(f'{device.name}: ', '', 1)
    users = (await session.scalars(select(User).outerjoin(UserDevice, (UserDevice.user_id == User.id) & (UserDevice.device_id == device.id)).where(
        or_(User.role == "admin", UserDevice.device_id == device.id), User.is_active.is_(True), User.notifications_enabled.is_(True)))).all()
    for user in users:
        if not is_repeat or user.repeat_notifications_enabled:
            session.add(Notification(user_id=user.id, device_id=device.id, alert_id=alert.id, message=message, is_repeat=is_repeat))

async def set_alert(session, device, kind, violating, recovered, now, delay, value=None, limit=None):
    alert = await session.scalar(select(Alert).where(Alert.device_id == device.id, Alert.alert_type == kind,
                                                       Alert.status.in_(['pending', 'active'])).with_for_update())
    if alert is None and violating:
        alert = Alert(device_id=device.id, alert_type=kind, status='pending', triggered_at=now,
                      trigger_value=value, threshold_value=limit, repeat_count=0)
        session.add(alert)
        await session.flush()
    if alert is None:
        return
    if recovered or (alert.status == 'pending' and not violating):
        was_active = alert.status == 'active'
        alert.status = 'resolved'
        alert.resolved_at = now
        if was_active:
            await enqueue(session, device, alert, format_alert(kind, 'resolved', value, limit, device.name))
        return
    if alert.status == 'pending' and violating and now - alert.triggered_at >= timedelta(seconds=delay):
        alert.status = 'active'
        phase = 'triggered'
    elif alert.status == 'active' and alert.last_notification_at and now - alert.last_notification_at >= next_repeat_interval(alert.repeat_count):
        alert.repeat_count += 1
        phase = 'repeat'
    else:
        return
    last_measurement = None
    if kind == 'unavailable' and device.last_fresh_measurement_at is not None:
        last_measurement = await session.scalar(select(Measurement).where(
            Measurement.device_id == device.id, Measurement.measured_at == device.last_fresh_measurement_at
        ).order_by(Measurement.id.desc()).limit(1))
    alert.last_notification_at = now
    await enqueue(session, device, alert, format_alert(kind, phase, value, limit, device.name, last_measurement), is_repeat=phase == 'repeat')

async def evaluate(session, device, threshold, measurement, now):
    for metric in ('temperature', 'humidity'):
        value = getattr(measurement, metric)
        if value is None:
            continue
        low, high = getattr(threshold, metric + '_min'), getattr(threshold, metric + '_max')
        h = getattr(threshold, metric + '_hysteresis')
        await set_alert(session, device, metric + '_high', value > high, value <= high-h, now,
                        threshold.alert_delay_seconds, value, high)
        await set_alert(session, device, metric + '_low', value < low, value >= low+h, now,
                        threshold.alert_delay_seconds, value, low)
    bad = measurement.temperature is None or measurement.humidity is None
    await set_alert(session, device, 'sensor_error', bad, not bad, now, threshold.alert_delay_seconds)
