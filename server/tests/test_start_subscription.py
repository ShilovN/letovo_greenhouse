from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot import main as bot_main


@pytest.mark.asyncio
@pytest.mark.parametrize('device_exists', [True, False])
async def test_start_subscribes_to_greenhouse(monkeypatch, device_exists):
    user = SimpleNamespace(id=5, username='old', is_active=False, notifications_enabled=False)
    device = SimpleNamespace(id=7) if device_exists else None
    session = SimpleNamespace(scalar=AsyncMock(return_value=device), execute=AsyncMock())

    @asynccontextmanager
    async def begin():
        yield session

    monkeypatch.setattr(bot_main, 'Session', SimpleNamespace(begin=begin))
    monkeypatch.setattr(bot_main, 'get_user', AsyncMock(return_value=user))
    message = SimpleNamespace(from_user=SimpleNamespace(id=123, username='new'), answer=AsyncMock())
    await bot_main.start(message)

    assert user.is_active and user.notifications_enabled and user.username == 'new'
    if device_exists:
        session.execute.assert_awaited_once()
        query = str(session.execute.await_args.args[0])
        assert 'ON CONFLICT DO NOTHING' in query
        assert 'подписаны' in message.answer.await_args.args[0]
    else:
        session.execute.assert_not_awaited()
        assert 'ещё не подключена' in message.answer.await_args.args[0]


@pytest.mark.asyncio
async def test_old_settings_buttons_are_disabled():
    callback = SimpleNamespace(data='field:1:temperature_max', answer=AsyncMock())
    await bot_main.callback(callback)
    assert 'больше недоступен' in callback.answer.await_args.args[0]


@pytest.mark.asyncio
async def test_repeat_toggle_cancels_queued_repeats_and_preserves_other_settings(monkeypatch):
    user = SimpleNamespace(id=5, notifications_enabled=True, repeat_notifications_enabled=True)
    device = SimpleNamespace(id=7)
    session = SimpleNamespace(execute=AsyncMock())

    @asynccontextmanager
    async def begin():
        yield session

    monkeypatch.setattr(bot_main, 'Session', SimpleNamespace(begin=begin))
    monkeypatch.setattr(bot_main, 'accessible', AsyncMock(return_value=(user, [device])))
    monkeypatch.setattr(bot_main, 'notifications_view', AsyncMock(return_value=('ok', None)))
    callback = SimpleNamespace(data='notify:7:repeat:active', from_user=object(),
                               message=SimpleNamespace(edit_text=AsyncMock()), answer=AsyncMock())
    await bot_main.callback(callback)
    assert user.notifications_enabled and not user.repeat_notifications_enabled
    query = str(session.execute.await_args.args[0])
    assert 'notification_queue.is_repeat' in query and 'notification_queue.status' in query
    await bot_main.callback(callback)
    assert user.repeat_notifications_enabled
    assert session.execute.await_count == 1


def test_main_menu_has_no_settings():
    assert all('Настройки' not in button.text for row in bot_main.MENU.keyboard for button in row)
