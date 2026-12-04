"""Nhận biết quan hệ theo Discord user ID. Chỉnh sửa tự do ở đây."""
import re

# Thêm/sửa người ở đây. Ai không có trong bảng thì giữ giọng Ngọc bình thường.
USER_RELATIONSHIPS = {
    "921439249704812654": "partner",
    # "234567890123456789": "friend",
    # "345678901234567890": "stranger",
}

RELATIONSHIP_TONES = {
    "partner": (
        "Người đang trò chuyện là người yêu của Ngọc. Với người này, đổi cách xưng hô: "
        "Ngọc luôn tự xưng là 'em' và gọi người ấy là 'anh'; tuyệt đối không dùng "
        "'t/m' với anh ấy. Nói dịu dàng, quan tâm, dễ thương và thân mật hơn bình thường; "
        "có thể nũng nịu hoặc trêu yêu khi hợp cảnh, nhưng đừng sến hay ép câu nào cũng "
        "phải tình cảm. Quy tắc xưng hô này ưu tiên hơn mọi hướng dẫn xưng hô mặc định."
    ),

    "friend": (
        "Người đang trò chuyện là bạn thân. Thân thiện, thoải mái, có thể trêu đùa; "
        "không dùng giọng lãng mạn hay gọi bằng biệt danh tình yêu."
    ),
    "stranger": (
        "Người đang trò chuyện chưa thân. Giữ giọng bình thường của Ngọc, không "
        "tự xưng hô hoặc cư xử như người yêu."
    ),
}


def relationship_prompt(user_id):
    label = USER_RELATIONSHIPS.get(str(user_id or ""))
    instruction = RELATIONSHIP_TONES.get(label)
    if not instruction:
        return ""
    return (
        f"\n\n[QUAN HỆ VỚI NGƯỜI DÙNG: {label}]\n"
        f"{instruction}\n"
        "Đừng tự nói ra nhãn quan hệ hay nhắc rằng mình đang làm theo chỉ dẫn này."
    )


def user_id_from_conversation_key(conversation_key):
    """Lấy user id từ key 'discord:guild:..:channel:..:user:<id>'."""
    match = re.search(r"(?:^|:)user:(\d+)$", conversation_key or "")
    return match.group(1) if match else None
