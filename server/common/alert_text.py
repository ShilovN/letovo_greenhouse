"""Human-readable alert labels and Telegram messages."""

from zoneinfo import ZoneInfo

LABELS = {
    'temperature_high': 'Высокая температура',
    'temperature_low': 'Низкая температура',
    'humidity_high': 'Высокая влажность',
    'humidity_low': 'Низкая влажность',
    'unavailable': 'Устройство недоступно',
    'sensor_error': 'Ошибка датчика',
}


def display_value(value):
    return f'{value:.1f}'.replace('.', ',') if value is not None else '—'


def format_alert(kind, phase, value=None, limit=None, device_name=None, last_measurement=None):
    title = LABELS.get(kind, 'Предупреждение')
    prefix = f'{device_name}: ' if device_name else ''
    if kind == 'unavailable':
        if phase == 'resolved':
            return f'✅ {prefix}Связь восстановлена\n\nУстройство подключено и снова передаёт актуальные данные.'
        if phase == 'repeat':
            text = f'⚠️ {prefix}Устройство всё ещё недоступно\n\nУстройство по-прежнему отключено или не передаёт актуальные данные.'
        else:
            text = f'⚠️ {prefix}Устройство недоступно\n\nУстройство отключено или давно не передавало актуальные данные.'
        if last_measurement is not None:
            measured_at = last_measurement.measured_at.astimezone(ZoneInfo('Europe/Moscow')).strftime('%d.%m.%Y в %H:%M:%S МСК')
            temperature = f'{display_value(last_measurement.temperature)} °C' if last_measurement.temperature is not None else 'нет данных'
            humidity = f'{display_value(last_measurement.humidity)} %' if last_measurement.humidity is not None else 'нет данных'
            text += f'\n\nПоследние показания на {measured_at}:\n🌡 Температура: {temperature}\n💧 Влажность: {humidity}'
        else:
            text += '\n\nПоследних достоверных показаний пока нет.'
        return text
    if kind == 'sensor_error':
        if phase == 'resolved':
            return f'✅ {prefix}Датчики снова работают\n\nПоказания температуры и влажности поступают.'
        if phase == 'repeat':
            return f'⚠️ {prefix}По-прежнему нет показаний датчика\n\nТемпература или влажность всё ещё недоступны.'
        return f'⚠️ {prefix}Нет показаний датчика\n\nНе удалось получить температуру или влажность.'
    if kind in ('temperature_high', 'temperature_low', 'humidity_high', 'humidity_low'):
        temperature = kind.startswith('temperature_')
        metric, unit = ('Температура', '°C') if temperature else ('Влажность', '%')
        if phase == 'resolved':
            return f'✅ {prefix}{metric} вернулась в норму\n\nТекущее значение: {display_value(value)} {unit}'
        if phase == 'repeat':
            title = f'Проблема сохраняется: {title.lower()}'
        text = f'⚠️ {prefix}{title}\n\n{metric}: {display_value(value)} {unit}'
        if limit is not None:
            boundary = 'Максимум' if kind.endswith('_high') else 'Минимум'
            text += f'\n{boundary}: {display_value(limit)} {unit}'
        return text
    return f'⚠️ {prefix}{title}'
