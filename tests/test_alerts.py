from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import pytest
from backend.alert_service import set_alert

@pytest.mark.asyncio
async def test_repeat_delivery_respects_individual_preferences():
    from backend.alert_service import enqueue
    users = [SimpleNamespace(id=1, repeat_notifications_enabled=True),
             SimpleNamespace(id=2, repeat_notifications_enabled=False)]
    session = SimpleNamespace(scalar=AsyncMock(return_value=1),
        scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: users)), add=Mock())
    device = SimpleNamespace(id=1, name='Теплица')
    alert = SimpleNamespace(id=3)
    await enqueue(session, device, alert, 'Повтор', is_repeat=True)
    assert [call.args[0].user_id for call in session.add.call_args_list] == [1]
    assert session.add.call_args.args[0].is_repeat
    session.add.reset_mock()
    await enqueue(session, device, alert, 'Восстановлено')
    assert [call.args[0].user_id for call in session.add.call_args_list] == [1, 2]

class FakeSession:
    def __init__(self): self.alert = None
    async def scalar(self, query): return self.alert
    def add(self, item): self.alert = item
    async def flush(self): self.alert.id = 1

@pytest.mark.asyncio
async def test_delay_hysteresis_and_recovery(monkeypatch):
    enqueue = AsyncMock()
    monkeypatch.setattr('backend.alert_service.enqueue', enqueue)
    session = FakeSession(); device = SimpleNamespace(id=1, name='Test')
    now = datetime.now(timezone.utc)
    async def apply(value, seconds):
        await set_alert(session, device, 'temperature_high', value > 30, value <= 29, now+timedelta(seconds=seconds), 60, value, 30)
    await apply(31,0)
    assert session.alert.status == 'pending'
    await apply(31,59)
    assert session.alert.status == 'pending'
    await apply(31,60)
    assert session.alert.status == 'active' and enqueue.await_count == 1
    await apply(29.5,61)
    assert session.alert.status == 'active'
    await apply(31,1860)
    assert enqueue.await_count == 2
    await apply(29,1861)
    assert session.alert.status == 'resolved' and enqueue.await_count == 3

@pytest.mark.asyncio
async def test_pending_violation_must_be_continuous():
    session = FakeSession(); device = SimpleNamespace(id=1, name='Test'); now = datetime.now(timezone.utc)
    await set_alert(session,device,'temperature_high',True,False,now,60,31,30)
    await set_alert(session,device,'temperature_high',False,False,now+timedelta(seconds=30),60,29.5,30)
    assert session.alert.status == 'resolved'

@pytest.mark.asyncio
async def test_unavailable_alert_includes_saved_last_measurement(monkeypatch):
    enqueue = AsyncMock()
    monkeypatch.setattr('backend.alert_service.enqueue', enqueue)
    now = datetime(2026, 12, 4, 13, tzinfo=timezone.utc)
    last = SimpleNamespace(temperature=25.6, humidity=68.2, measured_at=now-timedelta(seconds=121))
    device = SimpleNamespace(id=1, name='Test', last_fresh_measurement_at=last.measured_at)
    session = FakeSession()
    session.scalar = AsyncMock(side_effect=[None, last])
    await set_alert(session, device, 'unavailable', True, False, now, 0)
    message = enqueue.await_args.args[3]
    assert 'Последние показания' in message and '25,6 °C' in message and '68,2 %' in message

@pytest.mark.asyncio
async def test_repeat_schedule_progresses_and_survives_reload(monkeypatch):
    from backend.alert_service import REPEAT_INTERVALS

    enqueue = AsyncMock()
    monkeypatch.setattr('backend.alert_service.enqueue', enqueue)
    session = FakeSession()
    device = SimpleNamespace(id=1, name='Теплица')
    current = datetime(2026, 12, 5, tzinfo=timezone.utc)
    await set_alert(session, device, 'temperature_high', True, False, current, 0, 36, 35)
    assert enqueue.await_count == 1 and session.alert.repeat_count == 0

    for index, interval in enumerate(REPEAT_INTERVALS):
        await set_alert(session, device, 'temperature_high', True, False,
                        current + interval - timedelta(seconds=1), 0, 36, 35)
        assert enqueue.await_count == index + 1
        current += interval
        await set_alert(session, device, 'temperature_high', True, False, current, 0, 36, 35)
        assert enqueue.await_count == index + 2
        assert session.alert.repeat_count == index + 1

    # A fresh session sees the persisted counter and continues at 30 days.
    reloaded = FakeSession()
    reloaded.alert = session.alert
    await set_alert(reloaded, device, 'temperature_high', True, False,
                    current + timedelta(days=29), 0, 36, 35)
    assert enqueue.await_count == 11
    await set_alert(reloaded, device, 'temperature_high', True, False,
                    current + timedelta(days=30), 0, 36, 35)
    assert enqueue.await_count == 12


@pytest.mark.asyncio
async def test_long_outage_does_not_send_backlog_in_burst(monkeypatch):
    enqueue = AsyncMock()
    monkeypatch.setattr('backend.alert_service.enqueue', enqueue)
    session = FakeSession()
    device = SimpleNamespace(id=1, name='Теплица')
    now = datetime(2026, 12, 5, tzinfo=timezone.utc)
    await set_alert(session, device, 'temperature_high', True, False, now, 0, 36, 35)
    await set_alert(session, device, 'temperature_high', True, False, now+timedelta(days=30), 0, 36, 35)
    await set_alert(session, device, 'temperature_high', True, False, now+timedelta(days=30), 0, 36, 35)
    assert enqueue.await_count == 2 and session.alert.repeat_count == 1


@pytest.mark.asyncio
async def test_new_alert_starts_repeat_schedule_from_beginning(monkeypatch):
    enqueue = AsyncMock()
    monkeypatch.setattr('backend.alert_service.enqueue', enqueue)
    session = FakeSession()
    device = SimpleNamespace(id=1, name='Теплица')
    now = datetime(2026, 12, 5, tzinfo=timezone.utc)
    await set_alert(session, device, 'temperature_high', True, False, now, 0, 36, 35)
    await set_alert(session, device, 'temperature_high', True, False, now+timedelta(minutes=30), 0, 36, 35)
    await set_alert(session, device, 'temperature_high', False, True, now+timedelta(minutes=31), 0, 28, 35)
    assert session.alert.status == 'resolved'
    session.alert = None
    await set_alert(session, device, 'temperature_high', True, False, now+timedelta(minutes=32), 0, 36, 35)
    assert session.alert.repeat_count == 0
