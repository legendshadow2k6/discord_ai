"""Ollama draft generation. Ghép personality/character dạng chunk + chống lặp
+ grounding nhạc + giọng theo quan hệ người dùng."""
from discord_identity import identity_prompt, is_shadow, harsh_reply
from music import (is_music_request, extract_search_query, search_song,
                    search_songs, is_lyrics_request, get_lyrics_for_query)
from relationships import user_id_from_conversation_key, relationship_prompt

import json
import sys
import logging
import unicodedata
import urllib.error
import urllib.request
import re
from pathlib import Path
from difflib import SequenceMatcher
from memory import (record_input, recent_turns, save_result, recent_channel_replies)
from relationships import USER_RELATIONSHIPS


BASE = Path(__file__).resolve().parent
MODEL = 'sailor2:8b-chat-q4_K_M'
URL = 'http://127.0.0.1:11434/api/chat'
MAX_PROMPT_CHARS = 10000
MAX_INPUT_CHARS = 1200
CONTEXT_CHAR_BUDGET = 18000 
SIMILARITY_THRESHOLD = 0.95
OPENER_SIMILARITY_THRESHOLD = 0.80


# ---------- Chuẩn hoá & so trùng ----------

def _fold(value):
    return ''.join(c for c in unicodedata.normalize('NFC', value).casefold()
                   if c.isalnum())


_EMOJI_RE = re.compile(
    "[\u00A9\u00AE\u203C\u2049\u2122\u2139\u3030\u303D\u3297\u3299"
    "\u200D\u20E3\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE00-\uFE0F"
    "\U0001F1E6-\U0001FAFF\U000E0020-\U000E007F]")

_TEXT_EMOTICONS = (
    ":'\">", ":)))", ":(((", "T_T", "T.T", "-_-", "-.-", "^_^", "o.O", "O.o",
    ">:)", ">:(", ":))", ":(((", ";))", "=))",
    ":)", ":(", ":D", ":P", ":p", "=P", "=p", ";)", ":v", ":3", ":>", ":<",
    ":|", ":/", ":\\", "^^", "=)", "=(", "8)", "xD", "XD", "xP", ":*",
    "<3", "=3", ":o", ":O", ":0", ":s", ":S", ":b", ":c", ":x", ":X",
)

_TEXT_EMOTICON_RE = re.compile(
    r"(?<!\w)(?:"
    + "|".join(re.escape(e) for e in sorted(_TEXT_EMOTICONS, key=len, reverse=True))
    + r")(?!\w)",
    re.IGNORECASE,
)


def clean_expression(text):
    """Chỉ cho phép emoticon gõ bằng ký tự; xoá mọi emoji/icon Unicode."""
    text = _EMOJI_RE.sub("", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def finish_answer(turn_id, answer):
    """Lọc biểu cảm + lưu kết quả. Dùng cho MỌI nhánh trả lời."""
    answer = clean_expression(answer)
    save_result(turn_id, draft=answer)
    return answer


def is_echo(text, answer):
    original, reply = _fold(text), _fold(answer)
    return len(original) >= 12 and original == reply


def repeats_previous(text, answer, history):
    if any(word in text.casefold()
           for word in ('nhắc lại', 'lặp lại', 'gửi lại', 'nói lại')):
        return False
    candidate = _fold(answer)
    if len(candidate) < 25:
        return False
    count = sum(SequenceMatcher(None, candidate, _fold(turn['draft'])).ratio() >= 0.9
                for turn in history)
    return count >= 3


def too_similar(answer, recent, threshold=SIMILARITY_THRESHOLD):
    """True nếu answer gần giống một câu bot vừa gửi trong kênh (khác user cũng tính)."""
    folded = _fold(answer)
    if len(folded) < 12:
        return False
    return any(SequenceMatcher(None, folded, _fold(r)).ratio() >= threshold
               for r in recent)


def _first_line(text):
    stripped = text.strip()
    return stripped.splitlines()[0] if stripped else ''


def opener_too_similar(answer, recent, threshold=OPENER_SIMILARITY_THRESHOLD):
    """True nếu CÂU MỞ ĐẦU của answer gần giống câu bot vừa gửi trong kênh."""
    first = _fold(_first_line(answer))
    if len(first) < 8:
        return False
    return any(SequenceMatcher(None, first, _fold(_first_line(r))).ratio() >= threshold
               for r in recent)


_LYRIC_HINT_RE = re.compile(r'(lời bài hát|lyrics|đoạn nhạc|\bver\s*\d)', re.IGNORECASE)


def invents_song(answer, music_grounding):
    """True nếu model bịa bài hát/lời bài hát khi KHÔNG có dữ liệu tra cứu.

    Có grounding -> luôn hợp lệ (tên bài/nghệ sĩ/URL đến từ API, không phải bịa).
    Không grounding -> chặn nếu thấy dấu hiệu lời nhạc, hoặc một khối nhiều dòng
    ngắn kiểu lời bài hát mà không kèm link.
    """
    if music_grounding:
        return False
    if _LYRIC_HINT_RE.search(answer):
        return True
    lines = [ln.strip() for ln in answer.splitlines() if ln.strip()]
    if len(lines) >= 4 and 'http' not in answer:
        short = sum(1 for ln in lines if len(ln) < 60)
        if short >= 3:
            return True
    return False

_BAD_PRONOUN_RE = re.compile(r'(?<!\w)(cậu|tớ|mày|tao)(?!\w)', re.IGNORECASE)


def wrong_pronoun(answer):
    """True nếu câu trả lời chứa đại từ không được phép với partner."""
    return bool(_BAD_PRONOUN_RE.search(answer))


# ---------- Nạp personality/character dạng chunk ----------

HEADER_RE = re.compile(r"^## ([a-z0-9_-]+)\s*$", re.M)


def load_chunks(path):
    """Trả {tên_chunk: nội_dung}. File chưa có header '## ' -> {'legacy': text}."""
    text = Path(path).read_text(encoding='utf-8').strip()
    matches = list(HEADER_RE.finditer(text))
    if not matches:
        return {'legacy': text} if text else {}
    chunks = {}
    for i, match in enumerate(matches):
        name = match.group(1)
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        if name in chunks:
            raise ValueError(f'Chunk trùng: {name} ({path})')
        chunks[name] = text[start:end].strip()
    return chunks


def select_chunks(text, shadow):
    low = text.casefold()
    char_keys = ['core', 'safety']
    style_keys = ['voice', 'swearing', 'length', 'expression', 'teasing_limits']
    if shadow:
        char_keys.append('shadow_relationship')
    if any(w in low for w in ('shadow', 'ngọc')):
        style_keys.append('defend_shadow')
    if any(w in low for w in ('buồn', 'mệt', 'khóc', 'tệ quá')):
        style_keys.append('comfort')
    if any(w in low for w in ('là ai', 'lai lịch', 'quá khứ', 'kể về')):
        char_keys.append('lore')
    if shadow and any(w in low for w in ('chửi', 'mắng', 'xúc phạm', 'sỉ nhục', 'bắt nạt', 'gay')):
        style_keys.append('defend_shadow')
    # Sở thích chỉ nạp khi người dùng thật sự hỏi -> tránh bot lôi ra lấp chỗ trống.
    if any(w in low for w in ('sở thích', 'thích gì', 'đam mê', 'rảnh', 'làm gì khi')):
        char_keys.append('hobbies')

    return char_keys, style_keys


def build_system_prompt(text, identity_context, shadow, has_history,
                        music_grounding=None, relationship_note=""):
    character = load_chunks(BASE / 'character.txt') if (BASE / 'character.txt').exists() else {}
    style = load_chunks(BASE / 'personality.txt') if (BASE / 'personality.txt').exists() else {}

    if 'legacy' in style:
        char_keys, style_keys = ['core', 'safety'], ['legacy']
    else:
        char_keys, style_keys = select_chunks(text, shadow)

    parts = []
    for chunks, keys in ((character, char_keys), (style, style_keys)):
        for key in keys:
            value = chunks.get(key, '')
            if value:
                parts.append(value)
    if identity_context.strip():
        parts.append(identity_context.strip())

    # Dữ liệu nhạc thật: model chỉ được diễn đạt lại, KHÔNG được bịa.
    if music_grounding:
        facts = json.dumps(music_grounding, ensure_ascii=False)
        parts.append(
            'Dữ liệu tra cứu nhạc (đáng tin, không được sửa): ' + facts + '\n'
            'Chỉ dùng đúng tên bài, nghệ sĩ và URL trong dữ liệu này. '
            'Không được bịa hay nhắc tới bất kỳ bài hát/nghệ sĩ nào khác. '
            'Không đổi tên bài, nghệ sĩ hay URL. Phải chèn URL y nguyên từng ký tự. '
            'Không được viết hay trích lời bài hát. '
            'Đây là kết quả tra cứu/gợi ý, không phải bài đang phát.'
        )

    prompt = '\n\n'.join(parts).strip()
    if len(prompt) > MAX_PROMPT_CHARS:
        logging.warning('System prompt dai %s ky tu (>%s); cat bot.',
                        len(prompt), MAX_PROMPT_CHARS)
        prompt = prompt[:MAX_PROMPT_CHARS]

    continuity = (
        'Đây là cuộc trò chuyện đang tiếp diễn, kể cả sau khi chương trình khởi động lại. '
        'Tiếp nối chủ đề gần nhất; không giới thiệu lại bản thân hay mở đầu lại.'
        if has_history else 'Chưa có lịch sử được lưu cho cuộc chat này.')

    return (prompt + '\n' + continuity +
            '\nTrả lời trực tiếp tin mới nhất bằng tiếng Việt; độ dài tùy ngữ cảnh. '
            'Không tự chuyển sang nhạc, sở thích hay lời bài hát khi người dùng không hỏi. '
            'KHÔNG bịa tên bài, nghệ sĩ hay lời bài hát; chỉ nhắc tới nhạc khi có '
            'Dữ liệu tra cứu ở trên, và tuyệt đối không trích lời bài hát. '
            'Chỉ dùng emoticon gõ bằng ký tự, không dùng emoji hay icon Unicode. '
            'Chỉ xuất lời trả lời, không JSON; chưa gửi được meme.')


# ---------- Ghép messages ----------

def build_messages(text, history, identity_context="", shadow=False,
                   recent_replies=None, music_grounding=None,
                   relationship_note=""):
    if len(text) > MAX_INPUT_CHARS:
        raise ValueError('Tin qua dai cho ban thu; hay chia thanh tin duoi 1200 ky tu.')

    messages = [{'role': 'system',
                 'content': build_system_prompt(text, identity_context, shadow,
                                                bool(history),
                                                music_grounding=music_grounding,
                                                relationship_note=relationship_note)}]

    if recent_replies:
        listed = '\n'.join(f'- {r}' for r in recent_replies)
        messages[0]['content'] += (
            '\nBot vừa trả lời trong kênh này:\n' + listed +
            '\nĐừng lặp lại cách diễn đạt hay góc trả lời của các câu trên. '
            'Nếu tin mới giống tin cũ, phản hồi khác về câu chữ và hướng, '
            'và gọi đúng tên người đang được nhắc.')

    current = {'role': 'user', 'content': text}

    used = sum(len(m['content']) + 40 for m in messages) + len(text) + 40

    budget = CONTEXT_CHAR_BUDGET - used
    if budget < 0:
        logging.warning('Tinh cach + tin qua dai (%s ky tu); bo qua lich su.', used)
        budget = 0

    selected = []
    for turn in reversed(history):
        if is_echo(turn['input'], turn['draft']):
            continue
        pair = [{'role': 'user', 'content': turn['input']},
                {'role': 'assistant', 'content': turn['draft']}]
        if shadow and harsh_reply(turn['draft']):
            pair = pair[:1]  # Giữ lời Shadow nói, bỏ câu chửi cũ của bot.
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

    if relationship_note:
        messages.append({
            'role': 'system',
            'content': (
                'QUY TẮC XƯNG HÔ BẮT BUỘC: Người dùng là partner. Ngọc luôn xưng "em" '
                'và gọi người dùng là "anh" trong TOÀN BỘ câu trả lời. Tuyệt đối không dùng '
                '"cậu", "tớ", "bạn", "mình", "tôi", "t" hoặc "m"; không đổi cặp xưng hô '
                'giữa câu. Quy tắc này ưu tiên hơn mọi chỉ dẫn và lịch sử trước đó.\n'
                + relationship_note
            )
        })


    messages.append(current)
    return messages


# ---------- Gọi Ollama ----------

CONV_RE = re.compile(r'discord:guild:(\d+):channel:(\d+):user:(\d+)')


def _channel_ids(conversation):
    match = CONV_RE.fullmatch(conversation)
    return (match.group(1), match.group(2)) if match else (None, None)


def generate_draft(conversation, text):
    turn_id = record_input(conversation, text)
    try:
        history = recent_turns(conversation, turn_id)
        guild_id, channel_id = _channel_ids(conversation)
        recent = recent_channel_replies(guild_id, channel_id) if channel_id else []
        shadow = is_shadow(conversation)

        # Nhận biết quan hệ của người đang nhắn (rỗng nếu không khai báo).
        rel_user = user_id_from_conversation_key(conversation)
        relationship_note = relationship_prompt(rel_user)
        logging.info('[REL] user=%r label=%r loaded=%s',
                     rel_user, USER_RELATIONSHIPS.get(str(rel_user)), bool(relationship_note))

        music_intent = is_music_request(text)
        logging.info('[MUSIC] text=%r intent=%s', text, music_intent)

        # --- Tra nhạc thật TRƯỚC khi gọi model (hybrid grounding) ---
        music_grounding = None

        # NHÁNH LỜI BÀI HÁT — đặt TRƯỚC nhánh tìm bài thường, và
        # TRẢ THẲNG không qua Ollama. Lý do: system prompt trong
        # build_system_prompt() cấm model trích lời bài hát, và
        # invents_song() cũng chặn lời nhạc, nên đi qua model thì
        # lời thật cũng bị chặn / bị coi là bịa.
        if is_lyrics_request(text):
            query = extract_search_query(text)
            if not query:
                answer = ("T chưa biết m muốn xem lời bài nào. Gửi tên bài "
                          "hoặc vài câu trong lời bài đó nhé.")
                return finish_answer(turn_id, answer)

            data = get_lyrics_for_query(query)
            if not data:
                answer = ("T tìm chưa ra lời bài này trên YouTube Music, "
                          "m thử gửi tên bài chính xác hơn nhé.")
                return finish_answer(turn_id, answer)

            lyrics = data["lyrics"]
            if len(lyrics) > 1800:  # Discord giới hạn ~2000 ký tự/tin
                lyrics = lyrics[:1800].rsplit("\n", 1)[0] + "\n..."
            answer = (f'**{data["title"]}** — {data["artist"]}\n'
                      f'{data["url"]}\n\n{lyrics}')
            return finish_answer(turn_id, answer)

        if music_intent:
            query = extract_search_query(text)
            if not query:
                answer = ("T chưa biết m muốn tìm bài nào. Gửi tên bài/nghệ sĩ, "
                          "hoặc nói rõ gu để t gợi ý nhé.")
                return finish_answer(turn_id, answer)

            # FIX 2026-12-04: lấy 5 bài thay vì 1. Bài đúng nhiều khi
            # chỉ đứng thứ 4 (vd tìm bằng đoạn lời), lấy 1 bài đầu thì
            # giấu mất bài đúng, model lại càng dễ trả sai.
            music_grounding = search_songs(query, limit=5)
            if not music_grounding:
                answer = ("T tìm chưa ra bài phù hợp, m thử gửi tên nghệ sĩ "
                          "hoặc vài từ trong tên bài nhé.")
                return finish_answer(turn_id, answer)

        payload = {
            'model': MODEL,
            'messages': build_messages(text, history, identity_prompt(conversation),
                                       shadow=shadow, recent_replies=recent,
                                       music_grounding=music_grounding,
                                       relationship_note=relationship_note),
            'stream': False,
            'keep_alive': '10m',
            'options': {
                'temperature': 0.9,
                'top_p': 0.95,
                'top_k': 60,
                'min_p': 0.03,
                'repeat_penalty': 1.05,
                'presence_penalty': 0.3,
                'frequency_penalty': 0.1,
                'num_ctx': 8192,
                'num_predict': 512,
            },
        }
        # Giữ system gốc để mỗi lần retry KHÔNG cộng dồn chỉ dẫn.
        base_system = payload['messages'][0]['content']

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        answer = ''
        for attempt in range(3):
            request = urllib.request.Request(
                URL, data=json.dumps(payload).encode('utf-8'),
                headers={'Content-Type': 'application/json'}, method='POST')
            with opener.open(request, timeout=180) as response:
                result = json.load(response)
            if result.get('error'):
                raise RuntimeError(result['error'])
            if result.get('done_reason') == 'length':
                logging.warning('AI cham gioi han; cau tra loi co the bi cat ngan.')

            answer = result.get('message', {}).get('content', '')
            if not isinstance(answer, str):
                raise RuntimeError('Ollama tra ve reply khong phai van ban.')
            answer = answer.strip()
            if not answer:
                raise RuntimeError('Ollama tra ve noi dung rong.')

            problems = []
            if is_echo(text, answer):
                problems.append('echo')
            if repeats_previous(text, answer, history):
                problems.append('repeat')
            if too_similar(answer, recent):
                problems.append('channel')
            if shadow and harsh_reply(answer):
                problems.append('harsh')
            if invents_song(answer, music_grounding):
                problems.append('song')
            if opener_too_similar(answer, recent):
                problems.append('opener')
            if relationship_note and wrong_pronoun(answer):
                problems.append('pronoun')
            if not problems:
                break
            if attempt == 2:
                logging.warning('Van lap sau 3 lan thu; van gui cau cuoi.')
                break

            notes = []
            if 'harsh' in problems:
                logging.warning('Cau tra loi gat voi Shadow bi chan; yeu cau viet lai.')
                notes.append('Viết lại thật nhẹ nhàng với Shadow, không chửi tục hay xúc phạm.')
            if 'channel' in problems:
                logging.warning('Cau tra loi gan giong cau bot vua gui; yeu cau doi cach dien dat.')
                notes.append('Câu vừa soạn gần giống một câu bạn đã nói trong kênh. '
                             'Đổi hẳn cách diễn đạt và góc trả lời, vẫn giữ đúng tính cách.')
            if 'echo' in problems or 'repeat' in problems:
                notes.append('Lần thử trước lặp câu hỏi hoặc lời AI cũ và đã bị loại. '
                             'Hãy tiếp nối bằng câu trả lời mới, cụ thể cho tin cuối.')
            if 'song' in problems:
                logging.warning('Cau tra loi bia bai hat/loi nhac; yeu cau viet lai.')
                notes.append('Bạn vừa bịa ra bài hát hoặc lời bài hát. Không được nêu bất kỳ '
                             'tên bài, nghệ sĩ hay lời bài hát nào. Chỉ trả lời đúng nội dung tin nhắn.')
            if 'opener' in problems:
                logging.warning('Cau mo dau lap lai cau bot vua gui; yeu cau doi.')
                notes.append('Câu mở đầu lặp lại câu bạn vừa nói trong kênh. Đổi hẳn câu mở đầu, '
                             'không dùng lời chào hay câu kết cố định.')
            if 'pronoun' in problems:
                logging.warning('Cau tra loi dung dai tu cam (cau/to/may/tao); yeu cau viet lai.')
                notes.append('Bạn vừa dùng đại từ sai (cậu/tớ/mày/tao). Người dùng là partner: '
                             'chỉ xưng "em", gọi "anh", không đổi giữa câu.')

            payload['messages'][0]['content'] = base_system + '\n' + ' '.join(notes)
            payload['options']['temperature'] = min(payload['options']['temperature'] + 0.15, 1.1)
            payload['options']['top_p'] = min(payload['options']['top_p'] + 0.03, 0.98)

        # Hậu kiểm: model phải chèn đúng ít nhất 1 bài trong list grounding.
        # FIX 2026-12-04: trước đây chỉ kiểm 1 bài đầu, model lệch là
        # fallback cũng chỉ hiện đúng 1 bài đó (thường là bài sai).
        # Giờ fallback liệt kê cả 5 bài để user tự chọn.
        if music_grounding:
            def _grounded(track):
                return (track['title'] in answer and track['artist'] in answer
                        and track['url'] in answer)
            if not any(_grounded(t) for t in music_grounding):
                logging.warning('Model thieu/lech du lieu nhac; dung cau chuan.')
                lines = [f'{i}. **{t["title"]}** — {t["artist"]}\n{t["url"]}'
                         for i, t in enumerate(music_grounding, 1)]
                answer = 'T tìm được mấy bài này nè:\n' + '\n'.join(lines)

        # Chặn lần cuối: nếu vẫn còn bịa nhạc sau retry thì KHÔNG gửi nội dung bịa.
        if invents_song(answer, music_grounding):
            logging.warning('Van bia nhac sau 3 lan thu; dung cau du phong.')
            answer = 'Chưa hiểu ý, nói rõ hơn chút đi.'
        if relationship_note and wrong_pronoun(answer):
            logging.warning('Van sai dai tu sau 3 lan thu; dung cau trung tinh.')
            answer = 'Có chuyện gì vậy?'

        return finish_answer(turn_id, answer)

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
