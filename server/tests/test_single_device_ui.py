from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot import main as bot_main

@pytest.mark.asyncio
@pytest.mark.parametrize('devices,expected', [
    ([], 'Нет доступных устройств.'),
    ([SimpleNamespace(id=1, name='Теплица №1')], 'Показания'),
    ([SimpleNamespace(id=1, name='Первая'), SimpleNamespace(id=2, name='Вторая')], 'Выберите устройство:'),
])
async def test_menu_chooses_device_only_when_needed(monkeypatch, devices, expected):
    @asynccontextmanager
    async def begin():
        yield object()
    monkeypatch.setattr(bot_main, 'Session', SimpleNamespace(begin=begin))
    monkeypatch.setattr(bot_main, 'accessible', AsyncMock(return_value=(object(), devices)))
    view = AsyncMock(return_value=('Показания', None))
    monkeypatch.setattr(bot_main, 'initial_view', view)
    message = SimpleNamespace(answer=AsyncMock())
    await bot_main.choose(message, object(), 'read')
    assert message.answer.await_args.args[0] == expected
    assert view.await_count == (1 if len(devices) == 1 else 0)
