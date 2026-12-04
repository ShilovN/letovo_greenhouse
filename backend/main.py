import asyncio
import json
import logging
import random
from datetime import timedelta
import aiomqtt
from sqlalchemy import delete, select, update
from common.config import settings
from common.database import Session
from common.models import Alert, Device, Measurement, Threshold
from backend.alert_service import set_alert
from backend.website import start_site
from backend.measurement_service import now_utc, process_status, process_telemetry

from common.logging_config import configure_logging
configure_logging()
log = logging.getLogger('backend')
STARTED = now_utc()

async def mqtt_loop():
    delay = 1
    while True:
        try:
            async with aiomqtt.Client(settings.mqtt_host, port=settings.mqtt_port, username='backend',
                                      password=settings.mqtt_backend_password, keepalive=30) as client:
                await client.subscribe('greenhouse/+/telemetry', qos=1)
                await client.subscribe('greenhouse/+/status', qos=1)
                delay = 1
                async for message in client.messages:
                    try:
                        parts = str(message.topic).split('/')
                        if len(parts) != 3 or parts[0] != 'greenhouse':
                            continue
                        if parts[2] == 'telemetry':
                            measurement_id = await process_telemetry(parts[1], message.payload)
                            await client.publish(f'greenhouse/{parts[1]}/ack', json.dumps({'measurement_id': measurement_id, 'status': 'ok'}), qos=1, retain=False)
                        elif parts[2] == 'status':
                            await process_status(parts[1], message.payload)
                    except Exception:
                        log.exception('Rejected or failed MQTT message topic=%s', message.topic)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception('MQTT disconnected; retrying')
            await asyncio.sleep(delay + random.random())
            delay = min(delay * 2, 60)

async def monitor():
    while True:
        try:
            now = now_utc()
            async with Session.begin() as session:
                devices = (await session.scalars(select(Device).with_for_update())).all()
                for device in devices:
                    t = await session.scalar(select(Threshold).where(Threshold.device_id == device.id))
                    if not t:
                        continue
                    fresh = device.last_fresh_measurement_at and device.last_fresh_measurement_at >= STARTED and now - device.last_fresh_measurement_at <= timedelta(seconds=120)
                    unavailable = device.mqtt_status != 'online' or not fresh
                    if unavailable:
                        pending = (await session.scalars(select(Alert).where(Alert.device_id == device.id, Alert.status == 'pending', Alert.alert_type != 'unavailable'))).all()
                        for alert in pending:
                            alert.status = 'resolved'
                            alert.resolved_at = now
                    await set_alert(session, device, 'unavailable', unavailable, not unavailable, now, 0, t.repeat_interval_seconds)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception('Device monitoring failed')
        await asyncio.sleep(10)

async def cleanup():
    while True:
        try:
            async with Session.begin() as session:
                ids = select(Measurement.id).where(Measurement.received_at < now_utc() - timedelta(days=settings.retention_days)).limit(1000)
                result = await session.execute(delete(Measurement).where(Measurement.id.in_(ids)))
                count = result.rowcount
            await asyncio.sleep(1 if count == 1000 else 3600)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception('Cleanup failed')
            await asyncio.sleep(60)

async def main():
    while True:
        try:
            async with Session.begin() as session:
                await session.execute(update(Device).values(verified_since_start=False))
                await session.execute(update(Alert).where(Alert.status == 'pending').values(status='resolved', resolved_at=now_utc()))
            break
        except Exception:
            log.exception('Database unavailable during startup')
            await asyncio.sleep(5)
    runner = await start_site()
    try:
        await asyncio.gather(mqtt_loop(), monitor(), cleanup())
    finally:
        await runner.cleanup()

if __name__ == '__main__':
    asyncio.run(main())
