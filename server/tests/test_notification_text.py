from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.main import notifications_view
from common.alert_text import format_alert

@pytest.mark.parametrize('kind, phase, value, limit, expected', [
    ('temperature_high', 'triggered', 35.16, 35, ('Высокая температура', '35,2 °C', 'Максимум: 35,0 °C')),
    ('humidity_low', 'triggered', 29.34, 30, ('Низкая влажность', '29,3 %', 'Минимум: 30,0 %')),
    ('temperature_low', 'resolved', 16, 15, ('Температура вернулась в норму', '16,0 °C')),
    ('unavailable', 'triggered', None, None, ('Устройство недоступно',)),
    ('unavailable', 'resolved', None, None, ('Связь восстановлена',)),
    ('sensor_error', 'triggered', None, None, ('Нет показаний датчика',)),
    ('sensor_error', 'resolved', None, None, ('Датчики снова работают',)),
])
def test_notification_messages(kind, phase, value, limit, expected):
    text = format_alert(kind, phase, value, limit)
    assert all(part in text for part in expected)
    assert 'None' not in text

@pytest.mark.asyncio
async def test_history_shows_russian_text_and_state():
    alert = SimpleNamespace(alert_type='humidity_high', triggered_at=datetime(2026,12,4,12,tzinfo=timezone.utc),
                            resolved_at=datetime(2026,12,4,13,tzinfo=timezone.utc), trigger_value=91.236, threshold_value=90)
    session = SimpleNamespace(scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [alert])))
    user = SimpleNamespace(notifications_enabled=True, repeat_notifications_enabled=True)
    text, keyboard = await notifications_view(session, SimpleNamespace(id=1), user, 'history')
    assert 'Высокая влажность' in text and '91,2 %' in text and '16:00 МСК' in text
    assert 'humidity_high' not in text and 'resolved' not in text
    assert 'Выключить уведомления' in keyboard.inline_keyboard[0][0].text

@pytest.mark.asyncio
async def test_empty_active_shows_notification_setting():
    session = SimpleNamespace(scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [])))
    text, keyboard = await notifications_view(session, SimpleNamespace(id=1), SimpleNamespace(notifications_enabled=False, repeat_notifications_enabled=False))
    assert 'Сейчас всё спокойно' in text and 'выключены' in text
    assert 'Включить уведомления' in keyboard.inline_keyboard[0][0].text
    assert 'Повторные уведомления: выключены' in text
    assert 'Включить повторные' in keyboard.inline_keyboard[1][0].text

@pytest.mark.parametrize('kind,expected', [
    ('unavailable', 'всё ещё недоступно'),
    ('sensor_error', 'По-прежнему'),
    ('temperature_high', 'Проблема сохраняется'),
    ('humidity_low', 'Проблема сохраняется'),
])
def test_repeat_message_describes_ongoing_problem(kind, expected):
    assert expected in format_alert(kind, 'repeat', 36, 35)

@pytest.mark.parametrize('phase', ['triggered', 'repeat'])
def test_unavailable_message_uses_last_measurement(phase):
    last = SimpleNamespace(temperature=24.56, humidity=67.34, measured_at=datetime(2026,12,4,13,0,tzinfo=timezone.utc))
    text = format_alert('unavailable', phase, last_measurement=last)
    assert 'Последние показания на 04.12.2026 в 16:00:00 МСК' in text
    assert '24,6 °C' in text and '67,3 %' in text


def test_unavailable_message_without_measurements():
    assert 'показаний пока нет' in format_alert('unavailable', 'triggered')


def test_connection_restored_does_not_show_measurements():
    last = SimpleNamespace(temperature=24.5, humidity=67.3, measured_at=datetime(2026,12,4,13,0,tzinfo=timezone.utc))
    text = format_alert('unavailable', 'resolved', last_measurement=last)
    assert 'Связь восстановлена' in text
    assert '24,5' not in text and '67,3' not in text
