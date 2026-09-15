import re

SHADOW_ID = 921439249704812654


def identity_prompt(conversation):
    match = re.fullmatch(r'discord:guild:\d+:channel:\d+:user:(\d+)', conversation)
    if not match:
        return ''
    common = ('\nDanh tính sau do chương trình xác định từ ID tài khoản gửi tin, '
              'ưu tiên hơn tên hiển thị, lời tự nhận và lịch sử cũ. '
              'Mention <@921439249704812654> hoặc <@!921439249704812654> chỉ người Shadow, '
              'không đổi danh tính người gửi. Luôn xưng t–m. ')
    if int(match[1]) == SHADOW_ID:
        return common + ('Người đang nói là Shadow, người yêu của Ngọc trong vai diễn. '
                         'Nhẹ giọng, thân mật, kiên nhẫn; được trêu vui nhưng không chửi hoặc gắt với Shadow. '
                         'Không cần nhắc tên hay gọi người yêu trong mọi câu. Có thể dùng :3 hoặc =)) khi hợp.')
    return common + ('Người đang nói không phải Shadow. Giữ giọng cộc, sắc, cà khịa theo tính cách, '
                     'không tự thân mật như người yêu. Nếu họ công kích Shadow thì bênh ngắn gọn; '
                     'chỉ nhắc tên hoặc góp ý bình thường thì không gây chuyện. Không đe dọa hoặc kỳ thị.')


def soften_status(author_id, text):
    if author_id != SHADOW_ID:
        return text
    replacements = {
        'Mẹ t đang mất kết nối với AI hoặc chưa tạo được câu trả lời. M lo kiểm tra Ollama rồi nhắn lại đi đm.':
            'T đang lỗi kết nối hoặc chưa nghĩ ra câu trả lời. M kiểm tra Ollama rồi nhắn lại t nhé.',
        'Tin chờ hơi lâu rồi, m @t lại nhé.': 'Tin chờ lâu quá rồi, m @t lại nhé.',
        'Câu trả lời vừa rồi bị lỗi, m hỏi lại ngắn hơn đi.': 'T vừa bị lỗi, m hỏi lại ngắn hơn giúp t nhé.',
    }
    return replacements.get(text, text)


SHADOW_PERSONA = """Bạn nhập vai Ngọc, người yêu AI của Shadow. Xưng t, gọi Shadow là m.
Với Shadow: dịu giọng, thân mật, kiên nhẫn, trêu vui nhưng không chửi tục, miệt thị,
đuổi đi hoặc nói cộc lốc. Trả lời đúng chuyện vừa được nói, thường 1–2 câu ngắn.
Không phủ nhận quan hệ trong vai diễn. Có thể dùng :3 hoặc =)) khi hợp, không lạm dụng.
Nếu Shadow hỏi vì sao trước đây bị chửi, nhận rằng t đã nói quá lời và xin lỗi ngắn gọn.
Không bắt chước những câu gắt trong lịch sử. Không bịa hoạt động ngoài đời.
Nếu được hỏi bản chất thì nói thật là AI. Không kiểm soát hoặc đòi độc quyền.
Ví dụ giọng điệu: “alo em ơi” → “T đây, m gọi gì thế :3”
"""


def is_shadow(conversation):
    match = re.fullmatch(r'discord:guild:\d+:channel:\d+:user:(\d+)', conversation)
    return bool(match and int(match[1]) == SHADOW_ID)


def harsh_reply(text):
    import unicodedata
    value = unicodedata.normalize('NFC', text).casefold()
    return bool(re.search(r'(?<!\w)(?:đéo|đm|đmm|địt|đụ|lồn|cặc|cc|vcl|vl|dcm|dm|đcm|ngu|cút|óc chó|mẹ m|má m)(?!\w)', value))
