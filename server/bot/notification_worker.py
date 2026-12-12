import asyncio
import logging
from datetime import datetime, timedelta, timezone
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from sqlalchemy import select
from common.database import Session
from common.models import Notification, User

log = logging.getLogger(__name__)

async def work(bot):
    while True:
        try:
            sent = False
            async with Session.begin() as session:
                now = datetime.now(timezone.utc)
                item = await session.scalar(select(Notification).where(Notification.status == 'pending',
                    Notification.next_attempt_at <= now).order_by(Notification.id).with_for_update(skip_locked=True).limit(1))
                if item:
                    sent = True
                    user = await session.get(User, item.user_id)
                    if not user or not user.is_active or not user.notifications_enabled or (item.is_repeat and not user.repeat_notifications_enabled):
                        item.status = 'cancelled'
                    else:
                        try:
                            await bot.send_message(user.telegram_id, item.message)
                            item.status = 'sent'
                            item.sent_at = datetime.now(timezone.utc)
                            item.last_error = None
                        except TelegramForbiddenError:
                            item.status = 'failed'
                            item.last_error = 'Bot blocked by user'
                            user.notifications_enabled = False
                        except Exception as exc:
                            item.attempts += 1
                            delay = exc.retry_after if isinstance(exc, TelegramRetryAfter) else min(3600, 2 ** min(item.attempts, 11))
                            item.next_attempt_at = now + timedelta(seconds=delay)
                            item.last_error = type(exc).__name__
            if not sent:
                await asyncio.sleep(2)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception('Notification queue failed')
            await asyncio.sleep(5)
