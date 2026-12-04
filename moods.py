"""Cấu hình nhận diện nhạc: từ khoá, thể loại, mood. Chỉnh sửa mọi thứ ở đây.

Quy tắc:
- Key/cue viết THƯỜNG, KHÔNG DẤU (so trên chuỗi đã bỏ dấu qua fold()).
- MOODS: hàm mood_query() chọn key khớp DÀI NHẤT, không phải match đầu tiên.
  Vì vậy thứ tự trong tuple không còn quyết định kết quả nữa.
"""
import re
import unicodedata


def fold(text):
    """Bỏ dấu + viết thường để so khớp."""
    text = unicodedata.normalize("NFD", text.casefold())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    # FIX: 'đ' không tách được bằng NFD nên phải đổi tay, nếu không
    # 'để' -> 'đe' (không khớp 'de'), 'đêm' -> 'đem' (không khớp 'dem').
    return text.replace("đ", "d")


# --- Từ khoá chung: xuất hiện là gần chắc chắn hỏi nhạc ---
STRONG_CUES = (
    "nhac", "playlist", "song", "music", "track", "nghe gi", "goi y nhac",
)

# --- Từ khoá thể loại / mood rõ ràng (một mình cũng đủ nhận diện) ---
GENRE_CUES = (
    "lofi", "lo-fi", "chill", "rap", "hiphop", "hip hop", "rock", "ballad",
    "bolero", "edm", "remix", "jazz", "kpop", "vpop", "acoustic", "ost",
    "tru tinh", "vinahouse",
)

# --- Mẫu loại trừ: "bài tập" không phải xin nhạc ---
# FIX: bổ sung "bài viết / bài đăng / bài báo / bài này..." — trước đây
# chỉ cần có chữ "bai" là đã nhận là xin nhạc, rất dễ nhận nhầm.
EXCLUDE_RE = re.compile(
    r"bai\s+(tap|hoc|kiem|thi|van|toan|giai|thu|viet|dang|bao|nay|kia|do)"
)

# --- Bảng tâm trạng/thể loại -> từ khoá tra Spotify ---
MOODS = (
    # === Việt Nam đặc thù ===
    (("tru tinh", "nhac vang", "bolero", "nhac que huong"),
     "nhạc trữ tình Việt Nam"),
    (("vinahouse", "nhac dj", "lac lac", "remix viet"), "vinahouse"),
    (("rap viet", "nhac rap viet"), "rap Việt"),
    (("nhac tre", "vpop", "nhac viet"), "V-Pop"),
    (("nhac che",), "nhạc chế"),

    # === Thể loại quốc tế ===
    (("hip hop", "hip-hop", "hiphop", "trap"), "rap hip hop"),
    (("rap",), "rap"),
    (("rock ballad", "rock viet"), "rock Việt"),
    (("rock", "metal", "punk"), "rock"),
    (("ballad",), "ballad"),
    (("kpop", "nhac han", "nhac kpop"), "kpop"),
    (("us uk", "nhac au my", "nhac my", "billboard"), "us uk hits"),
    (("edm", "dance", "electronic", "nhac bay"), "edm dance"),
    (("jazz",), "jazz"),
    (("classical", "nhac co dien", "giao huong"), "classical"),
    (("acoustic", "guitar", "piano"), "acoustic"),
    (("anime", "nhac phim", "ost", "soundtrack"), "anime ost"),
    (("nhac game", "game"), "game soundtrack"),

    # === Theo hoạt động / thời điểm ===
    (("hoc tap", "hoc bai", "tap trung", "study", "lam viec", "khong loi", "instrumental"),
     "lofi instrumental study"),
    (("buoi toi", "ban dem", "dem khuya", "toi muon", "night"), "lofi night"),
    (("de ngu", "ngu ngon", "ru ngu", "sleep"), "lofi sleep"),
    (("chay bo", "gym", "tap the duc", "workout"), "workout music"),
    (("thien", "yoga", "meditation", "tinh tam"), "meditation music"),
    (("cafe", "quan ca phe", "chill cafe"), "lofi cafe"),
    (("du lich", "travel", "phuot"), "travel music"),
    (("tet", "xuan", "ngay tet"), "nhạc Tết"),

    # === Tâm trạng chung (đặt CUỐI) ===
    (("chill", "thu gian", "relax", "nhe nhang"), "lofi chill"),
    (("buon", "sad", "tam trang", "that tinh", "co don"), "Vietnamese sad pop"),
    (("vui", "nang dong", "soi dong", "party", "sung"), "Vietnamese upbeat pop"),
    (("lofi", "lo-fi"), "lofi"),
)

# FIX: tập hợp mọi key mood, để music.py biết một câu chỉ toàn từ mood
# (vd "chill", "nhạc buồn") thì KHÔNG phải tên bài cụ thể.
MOOD_KEYS = frozenset(key for keys, _ in MOODS for key in keys)


def mood_query(text):
    folded = fold(text)
    matches = [(len(key), query)
               for keys, query in MOODS
               for key in keys if key in folded]
    return max(matches, default=(0, None))[1]


def is_music_request(text):
    """True nếu tin nhắn có vẻ đang hỏi/xin nhạc."""
    folded = fold(text)
    if any(cue in folded for cue in STRONG_CUES):
        return True
    if any(cue in folded for cue in GENRE_CUES):
        return True
    # "bài" một mình vẫn tính, trừ "bài tập/bài học/bài viết/..."
    if "bai" in folded and not EXCLUDE_RE.search(folded):
        return True
    return False
