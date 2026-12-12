import asyncio
import io
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import CommandStart
from aiogram.types import Message, CallbackQuery, BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from sqlalchemy import select, func, update
from sqlalchemy.dialects.postgresql import insert
from common.alert_text import LABELS, display_value
from common.config import settings
from common.database import Session
from common.device_status import FRESHNESS_TIMEOUT, is_available
from common.models import Alert, Device, Measurement, Notification, Threshold, User, UserDevice
from bot.notification_worker import work

from common.logging_config import configure_logging
configure_logging()
router = Router()
MENU = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text='🌡 Показания'), KeyboardButton(text='📊 Графики')],
 [KeyboardButton(text='📋 Статистика'), KeyboardButton(text='📡 Состояние устройства')],
 [KeyboardButton(text='🔔 Уведомления')]], resize_keyboard=True)
PERIODS = {'1h': 1, '6h': 6, '24h': 24, '7d': 168, '30d': 720}
def keys(rows):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=label, callback_data=data) for label, data in row] for row in rows])

async def get_user(session, tg):
    user = await session.scalar(select(User).where(User.telegram_id == tg.id))
    if user is None:
        user = User(telegram_id=tg.id, username=tg.username, role='admin' if tg.id in settings.administrators else 'user', is_active=tg.id in settings.administrators)
        session.add(user)
        await session.flush()
    elif tg.id in settings.administrators:
        user.role, user.is_active = 'admin', True
    return user

async def accessible(session, tg, device_id=None, admin=False):
    user = await get_user(session, tg)
    if not user.is_active or (admin and user.role != 'admin'):
        return user, None
    q = select(Device)
    if user.role != 'admin':
        q = q.join(UserDevice, UserDevice.device_id == Device.id).where(UserDevice.user_id == user.id)
    if device_id is not None:
        q = q.where(Device.id == device_id)
    return user, (await session.scalars(q.order_by(Device.id))).all()

async def notifications_view(session, device, user, section='active'):
    if section not in ('active', 'history'):
        raise ValueError('Unknown notifications section')
    status = 'active' if section == 'active' else 'resolved'
    alerts = (await session.scalars(select(Alert).where(
        Alert.device_id == device.id, Alert.status == status,
        Alert.last_notification_at.is_not(None)
    ).order_by(Alert.triggered_at.desc()).limit(10))).all()
    enabled = user.notifications_enabled
    repeats_enabled = user.repeat_notifications_enabled
    lines = ['🔔 Уведомления', f'Автоматические уведомления: {"включены" if enabled else "выключены"}',
             f'Повторные уведомления: {"включены" if repeats_enabled else "выключены"}', '']
    lines.append('⚠️ Активные предупреждения' if section == 'active' else '📋 История предупреждений')
    if not alerts:
        lines.append('Сейчас всё спокойно.' if section == 'active' else 'История пока пуста.')
    for alert in alerts:
        label = LABELS.get(alert.alert_type, 'Предупреждение')
        timestamp = alert.triggered_at if section == 'active' else alert.resolved_at or alert.triggered_at
        date = timestamp.astimezone(ZoneInfo('Europe/Moscow')).strftime('%d.%m.%Y в %H:%M')
        line = f'\n{label}\n{"Началось" if section == "active" else "Завершилось"}: {date} МСК'
        if alert.trigger_value is not None and alert.alert_type.startswith(('temperature_', 'humidity_')):
            unit = '°C' if alert.alert_type.startswith('temperature_') else '%'
            line += f'\nЗначение при нарушении: {display_value(alert.trigger_value)} {unit}'
            if alert.threshold_value is not None:
                boundary = 'Максимум' if alert.alert_type.endswith('_high') else 'Минимум'
                line += f'\n{boundary}: {display_value(alert.threshold_value)} {unit}'
        lines.append(line)
    toggle = '🔕 Выключить уведомления' if enabled else '🔔 Включить уведомления'
    repeat_toggle = '🔕 Выключить повторные уведомления' if repeats_enabled else '🔔 Включить повторные уведомления'
    other = ('📋 История', 'history') if section == 'active' else ('⚠️ Активные', 'active')
    return '\n'.join(lines), keys([[ (toggle, f'notify:{device.id}:toggle:{section}') ],
                                  [(repeat_toggle, f'notify:{device.id}:repeat:{section}')],
                                  [(other[0], f'notify:{device.id}:{other[1]}')],
                                  [('🔄 Обновить', f'notify:{device.id}:{section}')]])

async def initial_view(session, device, action, single, user=None):
    if action in ('read', 'state'):
        return await reading(session, device, action == 'state', single), keys([[('🔄 Обновить', f'{action}:{device.id}')]])
    if action in ('graph', 'stats'):
        rows = [[(p, f'{action}period:{device.id}:{v}') for p, v in [('1 час','1h'),('6 часов','6h'),('24 часа','24h')]],
                [('7 дней', f'{action}period:{device.id}:7d'), ('30 дней', f'{action}period:{device.id}:30d')]]
        return 'Выберите период:', keys(rows)
    if action == 'alerts':
        return await notifications_view(session, device, user)
    raise ValueError('Unknown action')

async def choose(message, tg, action):
    async with Session.begin() as session:
        user, devices = await accessible(session, tg)
        if devices is None:
            text, keyboard = 'Доступ запрещён. Обратитесь к администратору.', None
        elif not devices:
            text, keyboard = 'Нет доступных устройств.', None
        elif len(devices) == 1:
            text, keyboard = await initial_view(session, devices[0], action, single=True, user=user)
        else:
            text = 'Выберите устройство:'
            keyboard = keys([[(d.name, f'{action}:{d.id}')] for d in devices])
    await message.answer(text, reply_markup=keyboard)

@router.message(CommandStart())
async def start(message: Message):
    async with Session.begin() as session:
        user = await get_user(session, message.from_user)
        user.username = message.from_user.username
        user.is_active = True
        user.notifications_enabled = True
        device = await session.scalar(select(Device).where(Device.device_id == 'greenhouse_01'))
        if device is not None:
            await session.execute(insert(UserDevice).values(user_id=user.id, device_id=device.id).on_conflict_do_nothing())
    if device is None:
        await message.answer('Теплица ещё не подключена. Попробуйте позже.', reply_markup=MENU)
    else:
        await message.answer('Вы подписаны на теплицу. Уведомления включены.', reply_markup=MENU)

@router.message(F.text.in_(['🌡 Показания', '📊 Графики', '📋 Статистика', '📡 Состояние устройства', '🔔 Уведомления']))
async def menu(message: Message):
    action = {'🌡 Показания':'read', '📊 Графики':'graph', '📋 Статистика':'stats', '📡 Состояние устройства':'state', '🔔 Уведомления':'alerts'}[message.text]
    await choose(message, message.from_user, action)

async def reading(s, device, status=False, single=False):
    now = datetime.now(timezone.utc)
    m = await s.scalar(select(Measurement).where(Measurement.device_id == device.id, Measurement.measured_at == device.last_fresh_measurement_at).order_by(Measurement.id.desc()).limit(1)) if device.last_fresh_measurement_at else None
    fresh = bool(m and is_available(m.measured_at, now))
    age = lambda dt: f'{max(0, int((now-dt).total_seconds()))} сек. назад' if dt else 'нет данных'
    if status:
        title = '📡 Состояние устройства' if single else f'📡 Состояние устройства\n{device.name}\nID: {device.device_id}'
        connection = '🟢 В сети' if fresh else '🔴 Недоступно'
        return f'{title}\n\n{connection}\nПоследнее измерение: {age(device.last_fresh_measurement_at)}'
    threshold = await s.scalar(select(Threshold).where(Threshold.device_id == device.id))
    def show(x, suffix): return f'{x:.1f} {suffix}' if x is not None else 'нет данных'
    warning = '⚠️ Данные устарели или устройство отключено' if not fresh else '✅ Данные актуальны'
    if m and threshold and fresh:
        if m.temperature is None or m.humidity is None: warning = '⚠️ Нет показаний датчика'
        elif not (threshold.temperature_min <= m.temperature <= threshold.temperature_max and threshold.humidity_min <= m.humidity <= threshold.humidity_max): warning = '⚠️ Показатель за установленной границей'
    return f'🌱 {"Показания теплицы" if single else device.name}\n\n🌡 Температура: {show(m.temperature, "°C") if m else "нет данных"}\n💧 Влажность: {show(m.humidity, "%") if m else "нет данных"}\n\n{warning}\n📡 MQTT: {device.mqtt_status}\nПоследнее измерение: {age(device.last_fresh_measurement_at)}'

@router.callback_query()
async def callback(c: CallbackQuery):
    try:
        parts = c.data.split(':')
        action = parts[0]
        if action == 'toggle':
            async with Session.begin() as s:
                user, devices = await accessible(s, c.from_user)
                if devices is None: raise PermissionError
                user.notifications_enabled = not user.notifications_enabled
                text = 'Уведомления включены' if user.notifications_enabled else 'Уведомления выключены'
            await c.answer(text, show_alert=True)
            return
        if action not in ('read', 'state', 'graph', 'stats', 'alerts', 'notify', 'graphperiod', 'statsperiod', 'plot'):
            await c.answer('Этот раздел больше недоступен.', show_alert=True)
            return
        device_id = int(parts[1])
        async with Session.begin() as s:
            user, devices = await accessible(s, c.from_user)
            d = next((item for item in devices or [] if item.id == device_id), None)
            if d is None: raise PermissionError
            single = len(devices) == 1
            if action in ('read', 'state', 'graph', 'stats', 'alerts'):
                text, keyboard = await initial_view(s, d, action, single, user=user)
                await c.message.edit_text(text, reply_markup=keyboard)
            elif action == 'notify':
                section = parts[2]
                if section == 'toggle':
                    user.notifications_enabled = not user.notifications_enabled
                    section = parts[3]
                elif section == 'repeat':
                    user.repeat_notifications_enabled = not user.repeat_notifications_enabled
                    if not user.repeat_notifications_enabled:
                        await s.execute(update(Notification).where(
                            Notification.user_id == user.id, Notification.status == 'pending',
                            Notification.is_repeat.is_(True)).values(status='cancelled'))
                    section = parts[3]
                text, keyboard = await notifications_view(s, d, user, section)
                try:
                    await c.message.edit_text(text, reply_markup=keyboard)
                except TelegramBadRequest as exc:
                    if 'message is not modified' not in str(exc).lower():
                        raise
            elif action == 'graphperiod':
                await c.message.edit_text('Выберите показатель:', reply_markup=keys([[('Температура', f'plot:{d.id}:{parts[2]}:temperature'), ('Влажность', f'plot:{d.id}:{parts[2]}:humidity')]]))
            elif action in ('statsperiod','plot'):
                period = PERIODS[parts[2]]
                since = datetime.now(timezone.utc)-timedelta(hours=period)
                criteria = (Measurement.device_id == d.id, Measurement.measured_at >= since, Measurement.measured_at <= datetime.now(timezone.utc))
                if action == 'statsperiod':
                    row = (await s.execute(select(func.avg(Measurement.temperature), func.min(Measurement.temperature), func.max(Measurement.temperature),
                                                  func.avg(Measurement.humidity), func.min(Measurement.humidity), func.max(Measurement.humidity)).where(*criteria))).one()
                    def stats(vals):
                        return ' / '.join(f'{v:.1f}' for v in vals) if vals[0] is not None else 'нет данных'
                    await c.message.answer(f'📋 {"Статистика" if single else d.name}\nСреднее / минимум / максимум\n🌡 {stats(row[0:3])} °C\n💧 {stats(row[3:6])} %')
                else:
                    field = parts[3]
                    if field not in ('temperature','humidity'): raise ValueError('invalid metric')
                    t = await s.scalar(select(Threshold).where(Threshold.device_id == d.id))
                    metric = getattr(Measurement, field)
                    bucket = max(10, int(period*3600/800))
                    group = func.floor(func.extract('epoch', Measurement.measured_at) / bucket)
                    rows = (await s.execute(select(func.min(Measurement.measured_at), func.avg(metric)).where(*criteria, metric.is_not(None)).group_by(group).order_by(group))).all()
                    if rows:
                        image = await asyncio.to_thread(plot, rows, getattr(t,field+'_min'), getattr(t,field+'_max'), period, field)
                        await c.message.answer_photo(BufferedInputFile(image, filename='graph.png'))
                    else: await c.message.answer('За этот период данных нет.')
        await c.answer()
    except PermissionError:
        await c.answer('Доступ запрещён', show_alert=True)
    except Exception:
        logging.exception('Callback failed')
        await c.answer('Не удалось выполнить действие', show_alert=True)

def plot(points, low, high, hours, field):
    fig, ax = plt.subplots(figsize=(9, 4))
    bucket = max(10, int(hours*3600/800))
    groups = {}
    for timestamp, value in points:
        key = int(timestamp.timestamp()) // bucket
        groups.setdefault(key, []).append((timestamp,value))
    xs, ys, previous = [], [], None
    for group in groups.values():
        time = group[0][0]
        if previous and (time-previous).total_seconds() > max(FRESHNESS_TIMEOUT.total_seconds(),bucket*2): xs.append(time); ys.append(float('nan'))
        xs.append(time); ys.append(sum(x[1] for x in group)/len(group)); previous = group[-1][0]
    ax.plot(xs, ys); ax.axhline(low, color='orange', linestyle='--'); ax.axhline(high, color='red', linestyle='--')
    ax.set_ylabel('°C' if field == 'temperature' else '%'); ax.set_xlabel('Время UTC'); ax.grid(True); fig.autofmt_xdate(); fig.tight_layout()
    out = io.BytesIO(); fig.savefig(out, format='png'); plt.close(fig); return out.getvalue()

async def main():
    bot = Bot(settings.bot_token)
    dp = Dispatcher(); dp.include_router(router)
    worker = asyncio.create_task(work(bot))
    try: await dp.start_polling(bot)
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        await bot.session.close()

if __name__ == '__main__': asyncio.run(main())
