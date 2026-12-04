"""Register a device in PostgreSQL; MQTT credentials are provisioned separately."""
import argparse
import asyncio
import re
from sqlalchemy import select
from common.database import Session
from common.models import Device, Threshold

async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('device_id')
    parser.add_argument('--name', default='Теплица №1')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', args.device_id) or args.device_id == 'backend':
        parser.error('Invalid or reserved device ID')
    async with Session.begin() as session:
        device = await session.scalar(select(Device).where(Device.device_id == args.device_id))
        if device is None:
            device = Device(device_id=args.device_id, name=args.name)
            session.add(device)
            await session.flush()
            session.add(Threshold(device_id=device.id))
            print('Device registered:', args.device_id)
        else:
            print('Already registered:', args.device_id)

if __name__ == '__main__': asyncio.run(main())
