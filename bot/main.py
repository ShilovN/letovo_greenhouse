import asyncio
import io
import logging
from datetime import datetime, timedelta, timezone
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart
from aiogram.types import Message, CallbackQuery, BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert
from common.config import settings
from common.database import Session
from common.models import Alert, Device, Measurement, Threshold, User, UserDevice
from bot.notification_worker import work

from common.logging_config import configure_logging
configure_logging()
router = Router()
MENU = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text='🌡 Показания'), KeyboardButton(text='📊 Графики')],
 [KeyboardButton(text='📋 Статистика'), KeyboardButton(text='📡 Состояние устройства')],
 [KeyboardButton(text='⚙️ Настройки'), KeyboardButton(text='🔔 Уведомления')]], resize_keyboard=True)
PERIODS = {'1h': 1, '6h': 6, '24h': 24, '7d': 168, '30d': 720}
FIELDS = {'temperature_min':'Минимальная температура', 'temperature_max':'Максимальная температура',
 'humidity_min':'Минимальная влажность', 'humidity_max':'Максимальная влажность',
 'temperature_hysteresis':'Гистерезис температуры', 'humidity_hysteresis':'Гистерезис влажности',
 'alert_delay_seconds':'Задержка (секунды)', 'repeat_interval_seconds':'Интервал повтора (секунды)'}

class Input(StatesGroup):
    value = State()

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

async def choose(message, tg, action):
    async with Session.begin() as s:
        user, devices = await accessible(s, tg, admin=action == 'settings')
        if devices is None:
            await message.answer('Доступ запрещён. Обратитесь к администратору.')
            return
        rows = [[(d.name, f'{action}:{d.id}')] for d in devices]
    await message.answer('Выберите устройство:' if rows else 'Нет доступных устройств.', reply_markup=keys(rows) if rows else None)

@router.message(CommandStart())
async def start(message: Message):
    async with Session.begin() as s:
        user = await get_user(s, message.from_user)
        active = user.is_active
    await message.answer('Добро пожаловать! Выберите действие.' if active else 'Запрос доступа зарегистрирован. Обратитесь к администратору.', reply_markup=MENU if active else None)

@router.message(F.text.in_(['🌡 Показания', '📊 Графики', '📋 Статистика', '📡 Состояние устройства', '⚙️ Настройки', '🔔 Уведомления']))
async def menu(message: Message):
    action = {'🌡 Показания':'read', '📊 Графики':'graph', '📋 Статистика':'stats', '📡 Состояние устройства':'state', '⚙️ Настройки':'settings', '🔔 Уведомления':'alerts'}[message.text]
    await choose(message, message.from_user, action)

async def reading(s, device, status=False):
    now = datetime.now(timezone.utc)
    m = await s.scalar(select(Measurement).where(Measurement.device_id == device.id, Measurement.measured_at == device.last_fresh_measurement_at).order_by(Measurement.id.desc()).limit(1)) if device.last_fresh_measurement_at else None
    fresh = bool(m and now - m.measured_at <= timedelta(seconds=120) and device.mqtt_status == 'online' and device.verified_since_start)
    age = lambda dt: f'{max(0, int((now-dt).total_seconds()))} сек. назад' if dt else 'нет данных'
    if status:
        return f'📡 {device.name}\nID: {device.device_id}\nMQTT: {device.mqtt_status}\nПоследний приём: {age(device.last_seen_at)}\nПоследнее актуальное измерение: {age(device.last_fresh_measurement_at)}\nRSSI: {device.last_rssi if device.last_rssi is not None else "—"} dBm\nДатчики: {"ошибка" if device.sensor_error else "проверьте свежесть данных" if not fresh else "исправны"}'
    threshold = await s.scalar(select(Threshold).where(Threshold.device_id == device.id))
    def show(x, suffix): return f'{x:g} {suffix}' if x is not None else 'нет данных'
    warning = '⚠️ Данные устарели или устройство отключено' if not fresh else '✅ Данные актуальны'
    if m and threshold and fresh:
        if m.temperature is None or m.humidity is None: warning = '⚠️ Нет показаний датчика'
        elif not (threshold.temperature_min <= m.temperature <= threshold.temperature_max and threshold.humidity_min <= m.humidity <= threshold.humidity_max): warning = '⚠️ Показатель за установленной границей'
    return f'🌱 {device.name}\n\n🌡 Температура: {show(m.temperature, "°C") if m else "нет данных"}\n💧 Влажность: {show(m.humidity, "%") if m else "нет данных"}\n\n{warning}\n📡 MQTT: {device.mqtt_status}\nПоследнее измерение: {age(device.last_fresh_measurement_at)}'

@router.callback_query()
async def callback(c: CallbackQuery, state: FSMContext):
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
        device_id = int(parts[1])
        async with Session.begin() as s:
            user, devices = await accessible(s, c.from_user, device_id, admin=action in ('settings','field','access','grant','approve'))
            if not devices: raise PermissionError
            d = devices[0]
            if action in ('read','state'):
                text = await reading(s, d, action == 'state')
                await c.message.edit_text(text, reply_markup=keys([[('🔄 Обновить', f'{action}:{d.id}')]]))
            elif action in ('graph','stats'):
                await c.message.edit_text('Выберите период:', reply_markup=keys([[(p, f'{action}period:{d.id}:{v}') for p,v in [('1 час','1h'),('6 часов','6h'),('24 часа','24h')]], [('7 дней', f'{action}period:{d.id}:7d'),('30 дней', f'{action}period:{d.id}:30d')]]))
            elif action == 'graphperiod':
                await c.message.edit_text('Выберите показатель:', reply_markup=keys([[('Температура', f'plot:{d.id}:{parts[2]}:temperature'), ('Влажность', f'plot:{d.id}:{parts[2]}:humidity')]]))
            elif action in ('statsperiod','plot'):
                period = PERIODS[parts[2]]
                since = datetime.now(timezone.utc)-timedelta(hours=period)
                criteria = (Measurement.device_id == d.id, Measurement.measured_at >= since, Measurement.measured_at <= datetime.now(timezone.utc))
                if action == 'statsperiod':
                    row = (await s.execute(select(func.avg(Measurement.temperature), func.min(Measurement.temperature), func.max(Measurement.temperature),
                                                  func.avg(Measurement.humidity), func.min(Measurement.humidity), func.max(Measurement.humidity),
                                                  func.count(Measurement.id)).where(*criteria))).one()
                    def stats(vals):
                        return ' / '.join(f'{v:.1f}' for v in vals) if vals[0] is not None else 'нет данных'
                    await c.message.answer(f'📋 {d.name}\nСреднее / минимум / максимум\n🌡 {stats(row[0:3])} °C\n💧 {stats(row[3:6])} %\nИзмерений: {row[6]}')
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
            elif action == 'settings':
                rows = [[(label, f'field:{d.id}:{field}')] for field,label in FIELDS.items()]
                rows.append([('👥 Пользователи и доступ', f'access:{d.id}')])
                await c.message.edit_text('Выберите настройку:', reply_markup=keys(rows))
            elif action == 'field':
                if parts[2] not in FIELDS: raise ValueError('invalid field')
                await state.set_state(Input.value)
                await state.update_data(device_id=d.id, field=parts[2])
                await c.message.answer(f'Введите значение: {FIELDS[parts[2]]}')
            elif action == 'alerts':
                alerts = (await s.scalars(select(Alert).where(Alert.device_id == d.id, Alert.status.in_(['active','resolved'])).order_by(Alert.triggered_at.desc()).limit(20))).all()
                text = '\n'.join(f'{a.triggered_at:%d.%m %H:%M} UTC — {a.alert_type}: {a.status}' for a in alerts) or 'Предупреждений пока нет.'
                await c.message.edit_text('Последние предупреждения:\n'+text, reply_markup=keys([[('Включить / выключить уведомления','toggle')]]))
            elif action == 'access':
                users = (await s.scalars(select(User).order_by(User.id).limit(100))).all()
                rows = [[(f'{"✅" if u.is_active else "⏳"} {u.telegram_id} {u.username or ""}',f'approve:{d.id}:{u.id}'), ('Доступ к устройству',f'grant:{d.id}:{u.id}')] for u in users if u.role != 'admin']
                await c.message.edit_text('Первой кнопкой включите/отключите пользователя, второй — доступ к выбранному устройству.', reply_markup=keys(rows) if rows else None)
            elif action in ('approve','grant'):
                target = await s.get(User, int(parts[2]))
                if target is None or target.role == 'admin': raise PermissionError
                if action == 'approve':
                    target.is_active = not target.is_active
                    text = 'Доступ включён' if target.is_active else 'Доступ отключён'
                else:
                    link = await s.get(UserDevice, (target.id,d.id))
                    if link: await s.delete(link); text = 'Доступ к устройству отозван'
                    else: s.add(UserDevice(user_id=target.id,device_id=d.id)); text = 'Доступ к устройству выдан'
                await c.answer(text, show_alert=True)
                return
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
        if previous and (time-previous).total_seconds() > max(120,bucket*2): xs.append(time); ys.append(float('nan'))
        xs.append(time); ys.append(sum(x[1] for x in group)/len(group)); previous = group[-1][0]
    ax.plot(xs, ys); ax.axhline(low, color='orange', linestyle='--'); ax.axhline(high, color='red', linestyle='--')
    ax.set_ylabel('°C' if field == 'temperature' else '%'); ax.set_xlabel('Время UTC'); ax.grid(True); fig.autofmt_xdate(); fig.tight_layout()
    out = io.BytesIO(); fig.savefig(out, format='png'); plt.close(fig); return out.getvalue()

@router.message(Input.value)
async def input_value(message: Message, state: FSMContext):
    data = await state.get_data()
    try:
        value = float(message.text.replace(',', '.'))
        import math
        if not math.isfinite(value): raise ValueError
        field = data['field']
        if field.endswith('_seconds') and (value < 0 or value > 604800 or not value.is_integer() or (field == 'repeat_interval_seconds' and value < 1)): raise ValueError
        if 'humidity' in field and not 0 <= value <= 100: raise ValueError
        if 'temperature' in field and not (-80 <= value <= 100): raise ValueError
        if 'hysteresis' in field and value < 0: raise ValueError
        async with Session.begin() as s:
            _, devices = await accessible(s, message.from_user, data['device_id'], admin=True)
            if not devices: raise PermissionError
            t = await s.scalar(select(Threshold).where(Threshold.device_id == devices[0].id).with_for_update())
            setattr(t, field, int(value) if field.endswith('_seconds') else value)
            if t.temperature_min >= t.temperature_max or t.humidity_min >= t.humidity_max or t.temperature_hysteresis > t.temperature_max-t.temperature_min or t.humidity_hysteresis > t.humidity_max-t.humidity_min: raise ValueError
        await state.clear()
        await message.answer('Настройка сохранена.')
    except (ValueError, TypeError): await message.answer('Некорректное значение или границы. Попробуйте ещё раз.')
    except PermissionError: await state.clear(); await message.answer('Доступ запрещён.')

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
