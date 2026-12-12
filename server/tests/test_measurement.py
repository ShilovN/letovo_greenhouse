import pytest
from backend.measurement_service import process_telemetry
from tests.test_schemas import VALID
import json

@pytest.mark.asyncio
async def test_mismatched_device_rejected_before_database():
    with pytest.raises(ValueError, match='does not match'):
        await process_telemetry('another', json.dumps(VALID).encode())

from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from backend import measurement_service

@pytest.mark.asyncio
@pytest.mark.parametrize('age,expected_online', [(0, True), (121, True), (299, True), (300, False), (None, False)])
async def test_only_fresh_measurement_restores_online(monkeypatch, age, expected_online):
    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    device = SimpleNamespace(id=1, mqtt_status='offline', last_fresh_measurement_at=None, verified_since_start=False)
    result = SimpleNamespace(scalar_one_or_none=lambda: 1)
    session = SimpleNamespace(scalar=AsyncMock(side_effect=[device, None] if expected_online else [device]), execute=AsyncMock(return_value=result))
    @asynccontextmanager
    async def begin():
        yield session
    monkeypatch.setattr(measurement_service, 'Session', SimpleNamespace(begin=begin))
    monkeypatch.setattr(measurement_service, 'now_utc', lambda: now)
    payload = {**VALID, 'timestamp': int((now - timedelta(seconds=age)).timestamp()) if age is not None else None}
    await process_telemetry('greenhouse_01', json.dumps(payload).encode())
    assert (device.mqtt_status == 'online') is expected_online
    assert device.verified_since_start is expected_online
