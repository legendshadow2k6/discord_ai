"""Chạy song song ai.py và memory.py. Bot server, chỉ trả lời khi được @mention."""
from discord_identity import soften_status
from memory import record_channel_reply
from ai import generate_draft, clean_expression

import asyncio
import getpass
import logging
import os
import re
import time
from collections import deque

import discord

from ai import generate_draft

LOG = logging.getLogger('ngoc.discord')

MAX_QUEUE = 10
MAX_AGE = 240
MAX_REPLY_CHARS = 2000


def question_for(message, bot_id):
    """Bỏ mention bot khỏi câu hỏi, thay mention người khác bằng @tên hiển thị."""
    if message.guild is None or message.author.bot or message.webhook_id:
        return None

    pattern = rf'<@!?{bot_id}>'
    # Phải có mention thật (không tính ping role hay thông báo trả lời).
    if not re.search(pattern, message.content):
        return None
    if not any(user.id == bot_id for user in message.mentions):
        return None

    text = message.content
    for user in message.mentions:
        if user.id == bot_id:
            continue
        name = user.display_name
        text = text.replace(f'<@{user.id}>', f'@{name}')
        text = text.replace(f'<@!{user.id}>', f'@{name}')

    return re.sub(pattern, '', text).strip()


def conversation_key(message):
    return (f'discord:guild:{message.guild.id}:channel:{message.channel.id}'
            f':user:{message.author.id}')


class NgocBot(discord.Client):
    def __init__(self):
        intents = discord.Intents.none()
        intents.guilds = True
        intents.guild_messages = True
        intents.message_content = True   # BẮT BUỘC để đọc nội dung tin nhắn
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())

        self.jobs = asyncio.Queue(maxsize=MAX_QUEUE)
        self.seen = set()
        self.order = deque()
        self.worker = None

    async def setup_hook(self):
        self.worker = asyncio.create_task(self.reply_worker())

    async def on_ready(self):
        LOG.info('Da online: %s. Chi tra loi khi duoc @mention trong server.', self.user)

    async def safe_reply(self, message, text):
        text = clean_expression(soften_status(message.author.id, text))
        try:
            await message.reply(text, mention_author=False,
                                allowed_mentions=discord.AllowedMentions.none())
            return True
        except discord.HTTPException as exc:
            LOG.warning('Khong gui duoc tra loi (message=%s, HTTP=%s). Khong tu gui lai.',
                        message.id, exc.status)
            return False

    async def on_message(self, message):
        if self.user is None:
            return

        question = question_for(message, self.user.id)
        if question is None or message.id in self.seen:
            return

        self.seen.add(message.id)
        self.order.append(message.id)
        if len(self.order) > 4096:
            self.seen.discard(self.order.popleft())

        if not question:
            await self.safe_reply(message, 'T đây, m muốn nói gì?')
            return

        if len(question) > 1200:
            await self.safe_reply(message, 'M lo chia tin thành đoạn ngắn hơn đi, tối đa 1.200 ký tự mỗi tin.')
            return

        try:
            self.jobs.put_nowait((message, question, time.monotonic()))
        except asyncio.QueueFull:
            await self.safe_reply(message, 'T đang có nhiều tin chờ, m từ từ nhắn lại sau một chút.')

    async def reply_worker(self):
        # Mỗi lần chỉ suy luận một tin; asyncio.to_thread giữ heartbeat Discord phản hồi.
        while True:
            message, question, started = await self.jobs.get()
            try:
                if time.monotonic() - started > MAX_AGE:
                    await self.safe_reply(message, 'Tin chờ hơi lâu rồi, m @t lại nhé.')
                    continue

                try:
                    async with message.channel.typing():
                        answer = await asyncio.to_thread(
                            generate_draft, conversation_key(message), question)
                except Exception as exc:
                    LOG.error('Loi AI: %s', type(exc).__name__)
                    await self.safe_reply(
                        message,
                        'Mẹ t đang mất kết nối với AI hoặc chưa tạo được câu trả lời. '
                        'M lo kiểm tra Ollama rồi nhắn lại đi đm.')
                    continue

                if not isinstance(answer, str) or not answer.strip() or len(answer) > MAX_REPLY_CHARS:
                    LOG.warning('Cau tra loi rong/qua dai; khong gui ban dang do.')
                    await self.safe_reply(message, 'Câu trả lời vừa rồi bị lỗi, m hỏi lại ngắn hơn đi.')
                    continue

                # Chỉ ghi vào lịch sử chống lặp SAU khi Discord xác nhận đã gửi.
                sent = await self.safe_reply(message, answer)
                if sent:
                    try:
                        record_channel_reply(message.guild.id, message.channel.id,
                                             message.author.id, answer)
                    except Exception as exc:
                        LOG.warning('Khong luu duoc channel reply: %s', type(exc).__name__)
            except Exception as exc:
                LOG.exception('Loi AI khi xu ly message=%s', message.id)   # in cả traceback
                await self.safe_reply(message, '...')

            finally:
                self.jobs.task_done()

    async def close(self):
        if self.worker:
            self.worker.cancel()
            try:
                await self.worker
            except asyncio.CancelledError:
                pass
        await super().close()


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    token = os.environ.get('DISCORD_BOT_TOKEN', '').strip()
    if not token:
        token = getpass.getpass('Dan BOT TOKEN roi Enter (khong hien ky tu): ').strip()
    if not token:
        print('Chua co bot token. Lay token trong Discord Developer Portal > Bot.')
        return

    client = NgocBot()
    try:
        client.run(token)
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
