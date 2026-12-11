from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.main import reading


@pytest.mark.asyncio
@pytest.mark.parametrize('seconds,status,verified,expected', [
    (10, 'online', True, '🟢 В сети'),
    (121, 'online', True, '🟢 В сети'),
    (299, 'offline', False, '🟢 В сети'),
    (300, 'online', True, '🔴 Недоступно'),
    (10, 'offline', True, '🟢 В сети'),
    (10, 'online', False, '🟢 В сети'),
])
async def test_device_status_displays_freshness_without_technical_details(seconds, status, verified, expected):
    measured_at = datetime.now(timezone.utc) - timedelta(seconds=seconds)
    device = SimpleNamespace(id=1, name='Теплица №1', device_id='greenhouse_01',
        last_fresh_measurement_at=measured_at, mqtt_status=status, verified_since_start=verified)
    session = SimpleNamespace(scalar=AsyncMock(return_value=SimpleNamespace(measured_at=measured_at)))
    text = await reading(session, device, status=True, single=True)
    assert expected in text and 'Последнее измерение:' in text
    assert all(part not in text for part in ('MQTT', 'RSSI', 'Последний приём', 'Датчики:', 'greenhouse_01'))
