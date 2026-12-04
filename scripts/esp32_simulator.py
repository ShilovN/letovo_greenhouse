"""TLS MQTT 3.1.1 ESP32 simulator. Use --help for fault scenarios."""
import argparse
import asyncio
import json
import math
import random
import ssl
import time
import uuid
import aiomqtt

async def run(args):
    context = ssl.create_default_context(cafile=args.ca)
    root = f'greenhouse/{args.device}'
    pending = {}
    last = None
    will = aiomqtt.Will(f'{root}/status', json.dumps({'device_id':args.device, 'status':'offline'}), qos=1, retain=True)
    while True:
        try:
            async with aiomqtt.Client(args.host, args.port, username=args.device, password=args.password,
                                      tls_context=context, keepalive=30, will=will, protocol=aiomqtt.ProtocolVersion.V311) as client:
                await client.subscribe(f'{root}/ack', qos=1)
                await client.publish(f'{root}/status', json.dumps({'device_id':args.device,'status':'online'}), qos=1, retain=True)
                async def receive():
                    async for msg in client.messages:
                        try:
                            ack = json.loads(msg.payload)
                            if ack.get('status') == 'ok': pending.pop(ack.get('measurement_id'), None)
                            print('ACK', ack, flush=True)
                        except (ValueError, TypeError): print('Invalid ACK', flush=True)
                task = asyncio.create_task(receive())
                start = time.monotonic()
                next_sample = 0
                try:
                    while True:
                        now = time.monotonic()
                        if args.disconnect_after and now-start >= args.disconnect_after:
                            await client.publish(f'{root}/status', json.dumps({'device_id':args.device,'status':'offline'}), qos=1, retain=True)
                            return
                        if now >= next_sample:
                            temperature = args.temperature if args.temperature is not None else 23 + 2*math.sin(now/150) + random.uniform(-.1,.1)
                            humidity = args.humidity if args.humidity is not None else 60 + 5*math.sin(now/200) + random.uniform(-.2,.2)
                            data = {'device_id':args.device, 'measurement_id':str(uuid.uuid4()), 'timestamp':int(time.time())-args.history_seconds,
                                    'temperature':round(temperature,1), 'humidity':round(humidity,1), 'rssi':-54}
                            payload = json.dumps(data)
                            if args.invalid: payload = '{invalid json'
                            await client.publish(f'{root}/telemetry', payload, qos=1, retain=False)
                            print('SEND', payload, flush=True)
                            if not args.invalid: pending[data['measurement_id']] = [payload, now]
                            if args.duplicate and last: await client.publish(f'{root}/telemetry', last, qos=1, retain=False)
                            last = payload
                            next_sample = now+args.interval
                        for item in list(pending.values()):
                            if now-item[1] >= 15:
                                await client.publish(f'{root}/telemetry', item[0], qos=1, retain=False)
                                item[1] = now
                                print('RETRY', item[0], flush=True)
                        await asyncio.sleep(1)
                finally:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        except asyncio.CancelledError: raise
        except Exception as e:
            print('Connection failed:', type(e).__name__, str(e), flush=True)
            await asyncio.sleep(5)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host', required=True); p.add_argument('--port', type=int, default=8883)
    p.add_argument('--device', default='greenhouse_01'); p.add_argument('--password', required=True)
    p.add_argument('--ca', required=True, help='CA certificate file; hostname verification remains enabled')
    p.add_argument('--temperature', type=float); p.add_argument('--humidity', type=float)
    p.add_argument('--interval', type=float, default=10); p.add_argument('--history-seconds', type=int, default=0)
    p.add_argument('--duplicate', action='store_true'); p.add_argument('--invalid', action='store_true')
    p.add_argument('--disconnect-after', type=int, default=0)
    args = p.parse_args()
    if args.interval <= 0 or args.history_seconds < 0: p.error('interval must be positive and history non-negative')
    try: asyncio.run(run(args))
    except KeyboardInterrupt: pass

if __name__ == '__main__': main()
