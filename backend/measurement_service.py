import logging
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from common.database import Session
from common.device_status import FRESHNESS_TIMEOUT
from common.models import Device, Measurement, Threshold
from common.schemas import Telemetry, Status
from backend.alert_service import evaluate

log = logging.getLogger(__name__)

def now_utc():
    return datetime.now(timezone.utc)

async def process_telemetry(topic_device, payload):
    data = Telemetry.model_validate_json(payload)
    if data.device_id != topic_device:
        raise ValueError('device_id does not match topic')
    now = now_utc()
    measured = datetime.fromtimestamp(data.timestamp, timezone.utc) if data.timestamp is not None else None
    async with Session.begin() as session:
        device = await session.scalar(select(Device).where(Device.device_id == topic_device).with_for_update())
        if device is None:
            raise ValueError('unregistered device')
        result = await session.execute(insert(Measurement).values(
            device_id=device.id, measurement_id=data.measurement_id, temperature=data.temperature,
            humidity=data.humidity, rssi=data.rssi, measured_at=measured, received_at=now
        ).on_conflict_do_nothing(index_elements=['device_id', 'measurement_id']).returning(Measurement.id))
        if result.scalar_one_or_none() is not None:
            device.last_seen_at = now
            fresh = measured is not None and now - FRESHNESS_TIMEOUT < measured <= now + timedelta(seconds=10)
            ordered = device.last_fresh_measurement_at is None or (measured is not None and measured > device.last_fresh_measurement_at)
            if fresh and ordered:
                device.mqtt_status = 'online'
                device.verified_since_start = True
                device.last_fresh_measurement_at = measured
                device.last_rssi = data.rssi
                device.sensor_error = data.temperature is None or data.humidity is None
                threshold = await session.scalar(select(Threshold).where(Threshold.device_id == device.id))
                if threshold:
                    await evaluate(session, device, threshold, data, now)
    return str(data.measurement_id)

async def process_status(topic_device, payload):
    data = Status.model_validate_json(payload)
    if data.device_id != topic_device:
        raise ValueError('device_id does not match topic')
    async with Session.begin() as session:
        device = await session.scalar(select(Device).where(Device.device_id == topic_device).with_for_update())
        if device is None:
            raise ValueError('unregistered device')
        device.mqtt_status = data.status
