from discord_identity import identity_prompt, is_shadow, SHADOW_PERSONA, harsh_reply
"""Ollama draft generation. Uses only the Python standard library."""
import json
import sys
import logging
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from difflib import SequenceMatcher

from memory import record_input, recent_turns, save_result

BASE = Path(__file__).resolve().parent
MODEL = 'qwen3:4b-instruct-2507-q4_K_M'
URL = 'http://127.0.0.1:11434/api/chat'


def is_echo(text, answer):
    def normalize(value):
        return ''.join(c for c in unicodedata.normalize('NFC', value).casefold()
                       if c.isalnum())
    original, reply = normalize(text), normalize(answer)
    return len(original) >= 12 and original == reply


def repeats_previous(text, answer, history):
    if any(word in text.casefold()
           for word in ('nhắc lại', 'lặp lại', 'gửi lại', 'nói lại')):
        return False

    def norm(value):
        return ''.join(
            c for c in unicodedata.normalize('NFC', value).casefold()
            if c.isalnum()
        )

    candidate = norm(answer)
    if len(candidate) < 25:
        return False

    count = sum(
        SequenceMatcher(None, candidate, norm(turn['draft'])).ratio() >= 0.9
        for turn in history
    )

    return count >= 3


def build_messages(text, history, identity_context="", shadow=False):
    persona = (BASE / 'personality.txt').read_text(encoding='utf-8').strip()
    if shadow:
        persona = SHADOW_PERSONA
    if len(persona) > 5000:
        raise ValueError('personality.txt qua dai; hay giu duoi 5000 ky tu.')
    if len(text) > 1200:
        raise ValueError('Tin qua dai cho ban thu; hay chia thanh tin duoi 1200 ky tu.')
    continuity = ('Đây là cuộc trò chuyện đang tiếp diễn, kể cả sau khi chương trình khởi động lại. '
                  'Tiếp nối chủ đề gần nhất; không giới thiệu lại bản thân hay mở đầu lại.'
                  if history else 'Chưa có lịch sử được lưu cho cuộc chat này.')
    messages = [{'role': 'system', 'content': persona + '\n' + continuity +
                 '\nTrả lời trực tiếp tin mới nhất bằng tiếng Việt. Mặc định chỉ 1–2 câu, khoảng 10–30 từ, một đoạn. Tin chào hoặc xác nhận chỉ cần vài từ. Chỉ viết dài khi anh yêu cầu giải thích chi tiết; không tự thêm lời khuyên, danh sách hay câu hỏi cho đủ ý. Mặc định không emoji hoặc icon; chỉ thỉnh thoảng dùng tối đa một emoji khi thật hợp. Không bắt chước độ dài và emoji của các câu trả lời cũ. Không chép câu hỏi '
                 'hoặc câu trả lời cũ. Không bịa hoạt động, sở thích hay thời gian vắng mặt. '
                 'Tính cách hiện tại ưu tiên hơn thông tin sai trong lời AI cũ. '
                 'Không gây áp lực hay đòi độc quyền. Lịch sử gồm cả bản nháp, không chứng minh '
                 'người dùng đã đọc. Chỉ xuất lời trả lời, không JSON; chưa gửi được meme.'}]
    # Recent expressive replies should not turn every turn into an emoji template.
    recent_has_emoji = any(
        any(0x1F000 <= ord(c) <= 0x1FAFF or 0x2600 <= ord(c) <= 0x27BF
            for c in turn['draft']) for turn in history[-3:])
    if recent_has_emoji:
        messages[0]['content'] += '\nBa lượt gần đây đã dùng emoji: lượt này không dùng emoji, icon hay mặt cười bằng ký tự.'
    messages[0]['content'] += identity_context
    current = {'role': 'user', 'content': text}
    # Approximate text budget for 4096 tokens; keep whole pairs, never split a turn.
    budget = 6000 - len(messages[0]['content'].encode('utf-8')) - len(current['content'].encode('utf-8'))
    if budget < 0:
        raise ValueError('Tinh cach va tin hien tai qua dai; hay rut gon de con cho giu mach chat.')
    selected = []
    for turn in reversed(history):
        if is_echo(turn['input'], turn['draft']):
            continue
        pair = [{'role': 'user', 'content': turn['input']},
                {'role': 'assistant', 'content': turn['draft']}]
        if shadow and harsh_reply(turn['draft']):
            pair = pair[:1]  # Keep what Shadow said, omit the old insulting reply.
        size = sum(len(item['content'].encode('utf-8')) + 40 for item in pair)
        if size > budget:
            break
        selected.insert(0, pair)
        budget -= size
    for pair in selected:
        messages.extend(pair)
    logging.info('[TRI NHO] Tim %s luot da luu; nap %s cap hoi-thoai vao AI.',
                 len(history), len(selected))
    if history and not selected:
        logging.warning('Khong du cho luot gan nhat. Rut gon personality.txt/tin nhan de giu mach.')
    messages.append(current)
    return messages


def generate_draft(conversation, text):
    turn_id = record_input(conversation, text)
    try:
        history = recent_turns(conversation, turn_id)
        payload = {'model': MODEL,
                   'messages': build_messages(text, history, identity_prompt(conversation), shadow=is_shadow(conversation)),
                   'stream': False, 'keep_alive': '10m',
                   'options': {'num_ctx': 4096, 'num_predict': 300, 'temperature': 0.45}}
        # Do not route local conversations through an environment HTTP proxy.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for attempt in range(2):
            request = urllib.request.Request(
                URL, data=json.dumps(payload).encode('utf-8'),
                headers={'Content-Type': 'application/json'}, method='POST')
            with opener.open(request, timeout=180) as response:
                result = json.load(response)
            if result.get('error'):
                raise RuntimeError(result['error'])
            if result.get('done_reason') == 'length':
                raise RuntimeError('AI het gioi han truoc khi hoan tat; khong dung ban nhap dang do.')
            # The separate thinking field is never displayed or saved as a reply.
            answer = result.get('message', {}).get('content', '')
            if not isinstance(answer, str):
                raise RuntimeError('Ollama tra ve reply khong phai van ban.')
            answer = answer.strip()
            if not answer:
                raise RuntimeError('Ollama tra ve noi dung rong.')
            if not is_echo(text, answer) and not repeats_previous(text, answer, history) and not (is_shadow(conversation) and harsh_reply(answer)):
                break
            if is_shadow(conversation) and harsh_reply(answer):
                logging.warning('Cau tra loi gat voi Shadow bi chan; yeu cau viet lai.')
                payload['messages'][0]['content'] += '\nViết lại thật nhẹ nhàng với Shadow, không chửi tục hay xúc phạm.'
            if attempt == 1:
                raise RuntimeError('Cau tra loi van lap hoac khong dung giong sau khi thu lai; khong gui.')
            logging.warning('AI lap lai noi dung; dang yeu cau soan lai mot lan.')
            payload['messages'][0]['content'] += (
                '\nLần thử trước lặp câu hỏi hoặc lời AI cũ và đã bị loại. '
                'Hãy tiếp nối cuộc trò chuyện bằng câu trả lời mới, cụ thể cho tin cuối.')
            payload['options']['temperature'] = 0.6
        save_result(turn_id, draft=answer)
        return answer
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode('utf-8', errors='replace')[:500]
        save_result(turn_id, error=detail)
        raise RuntimeError(f'Ollama HTTP {exc.code}: {detail}') from exc
    except Exception as exc:
        save_result(turn_id, error=str(exc))
        raise


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    print('Thu AI trong CMD; /exit de thoat. Cac cau tra loi chi la ban nhap.')
    while True:
        try:
            text = input('Ban: ').strip()
            if text == '/exit':
                break
            if text:
                print('AI:', generate_draft('terminal-test', text))
        except (KeyboardInterrupt, EOFError):
            break
        except Exception as exc:
            print('Loi AI:', exc)
