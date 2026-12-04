import hmac
from datetime import datetime, timedelta, timezone
from pathlib import Path
from aiohttp import BasicAuth, web
from sqlalchemy import func, select
from common.config import settings
from common.database import Session
from common.models import Device, Measurement

@web.middleware
async def authenticate(request, handler):
    try:
        auth = BasicAuth.decode(request.headers.get('Authorization', ''))
        allowed = bool(settings.site_password) and hmac.compare_digest(auth.login, settings.site_username) and hmac.compare_digest(auth.password, settings.site_password)
    except (ValueError, UnicodeError):
        allowed = False
    if not allowed:
        raise web.HTTPUnauthorized(headers={'WWW-Authenticate':'Basic realm="Greenhouse", charset="UTF-8"', 'Cache-Control':'no-store'})
    response = await handler(request)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response

async def index(request):
    return web.FileResponse(Path(__file__).parent / 'static' / 'index.html')

async def data(request):
    try:
        hours = int(request.query.get('hours', '24'))
        if hours not in (1, 6, 24, 168, 720): raise ValueError
        selected = request.query.get('device')
    except ValueError:
        raise web.HTTPBadRequest(text='Invalid period')
    now = datetime.now(timezone.utc)
    async with Session() as session:
        devices = (await session.scalars(select(Device).order_by(Device.id))).all()
        device = next((d for d in devices if d.device_id == selected), None) if selected else (devices[0] if devices else None)
        if selected and device is None: raise web.HTTPNotFound()
        result = {'devices':[{'id':d.device_id,'name':d.name} for d in devices], 'device':None, 'history':[]}
        if device:
            latest = await session.scalar(select(Measurement).where(Measurement.device_id == device.id, Measurement.measured_at == device.last_fresh_measurement_at).order_by(Measurement.id.desc()).limit(1)) if device.last_fresh_measurement_at else None
            fresh = bool(latest and device.verified_since_start and device.mqtt_status == 'online' and now-latest.measured_at <= timedelta(seconds=120))
            bucket = max(10, hours*3600//800)
            group = func.floor(func.extract('epoch', Measurement.measured_at)/bucket)
            rows = (await session.execute(select(func.min(Measurement.measured_at), func.avg(Measurement.temperature), func.avg(Measurement.humidity)).where(
                Measurement.device_id == device.id, Measurement.measured_at >= now-timedelta(hours=hours), Measurement.measured_at <= now).group_by(group).order_by(group))).all()
            result['device'] = {'id':device.device_id,'name':device.name,'mqtt_status':device.mqtt_status,'fresh':fresh,
                'sensor_error':device.sensor_error,'measured_at':latest.measured_at.isoformat() if latest else None,
                'temperature':latest.temperature if latest else None,'humidity':latest.humidity if latest else None}
            result['history'] = [{'time':row[0].isoformat(),'temperature':row[1],'humidity':row[2]} for row in rows]
    return web.json_response(result)

async def start_site():
    app = web.Application(middlewares=[authenticate])
    app.router.add_get('/', index)
    app.router.add_get('/api/data', data)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, '0.0.0.0', 8080).start()
    return runner
