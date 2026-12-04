from datetime import timedelta
from sqlalchemy import or_, select
from common.models import Alert, Notification, User, UserDevice

LABELS = {'temperature_high': 'Высокая температура', 'temperature_low': 'Низкая температура',
          'humidity_high': 'Высокая влажность', 'humidity_low': 'Низкая влажность',
          'unavailable': 'Устройство недоступно', 'sensor_error': 'Ошибка датчика'}

async def enqueue(session, device, alert, message):
    users = (await session.scalars(select(User).outerjoin(UserDevice, (UserDevice.user_id == User.id) & (UserDevice.device_id == device.id)).where(
        or_(User.role == "admin", UserDevice.device_id == device.id), User.is_active.is_(True), User.notifications_enabled.is_(True)))).all()
    for user in users:
        session.add(Notification(user_id=user.id, device_id=device.id, alert_id=alert.id, message=message))

async def set_alert(session, device, kind, violating, recovered, now, delay, repeat, value=None, limit=None):
    alert = await session.scalar(select(Alert).where(Alert.device_id == device.id, Alert.alert_type == kind,
                                                       Alert.status.in_(['pending', 'active'])).with_for_update())
    if alert is None and violating:
        alert = Alert(device_id=device.id, alert_type=kind, status='pending', triggered_at=now,
                      trigger_value=value, threshold_value=limit)
        session.add(alert)
        await session.flush()
    if alert is None:
        return
    if recovered or (alert.status == 'pending' and not violating):
        was_active = alert.status == 'active'
        alert.status = 'resolved'
        alert.resolved_at = now
        if was_active:
            await enqueue(session, device, alert, f'✅ {device.name}: восстановление — {LABELS[kind].lower()}. Значение: {value if value is not None else "—"}')
        return
    if alert.status == 'pending' and violating and now - alert.triggered_at >= timedelta(seconds=delay):
        alert.status = 'active'
        alert.last_notification_at = now
        await enqueue(session, device, alert, f'⚠️ {device.name}: {LABELS[kind]}. Значение: {value if value is not None else "—"}; граница: {limit if limit is not None else "—"}.')
    elif alert.status == 'active' and alert.last_notification_at and now - alert.last_notification_at >= timedelta(seconds=repeat):
        alert.last_notification_at = now
        await enqueue(session, device, alert, f'⚠️ {device.name}: {LABELS[kind]} сохраняется. Значение: {value if value is not None else "—"}.')

async def evaluate(session, device, threshold, measurement, now):
    for metric in ('temperature', 'humidity'):
        value = getattr(measurement, metric)
        if value is None:
            continue
        low, high = getattr(threshold, metric + '_min'), getattr(threshold, metric + '_max')
        h = getattr(threshold, metric + '_hysteresis')
        await set_alert(session, device, metric + '_high', value > high, value <= high-h, now,
                        threshold.alert_delay_seconds, threshold.repeat_interval_seconds, value, high)
        await set_alert(session, device, metric + '_low', value < low, value >= low+h, now,
                        threshold.alert_delay_seconds, threshold.repeat_interval_seconds, value, low)
    bad = measurement.temperature is None or measurement.humidity is None
    await set_alert(session, device, 'sensor_error', bad, not bad, now, threshold.alert_delay_seconds,
                    threshold.repeat_interval_seconds)
