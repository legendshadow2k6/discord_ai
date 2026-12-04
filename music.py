"""Tra cứu nhạc thật qua YouTube Music (ytmusicapi). Dữ liệu nhận diện ở moods.py.

Thay Spotify bằng YouTube Music để né lỗi 403 Development Mode / Premium
của Spotify. Không cần API key, không cần Premium, không cần client secret.

Cài đặt:
    pip install ytmusicapi        # Python 3.10+
    # thêm vào requirements_discord.txt: ytmusicapi

Lưu ý quan trọng:
- Dùng KHÔNG đăng nhập: YTMusic() trần. Search/browsing chạy được
  không cần auth; chỉ ghi playlist/thư viện mới cần auth.
- ĐỪNG dùng OAuth của ytmusicapi: OAuth đang lỗi từ 2025-08-29,
  token bị YTM từ chối HTTP 400 trên mọi request, kể cả search.
- Đây là thư viện KHÔNG chính thức, giả lập web client của YouTube
  Music. YouTube đổi giao diện là có thể gãy — khi đó chỉ cần
  `pip install -U ytmusicapi` lên bản mới nhất, không sửa code.

Giữ nguyên interface cũ để ai.py / discord_bot.py không cần sửa:
- extract_search_query(text) -> str | None
- search_songs(query, limit=5) -> list[{'title','artist','url','videoId'}]
- search_song(query) -> dict | None  (bài đầu tiên của search_songs)
Thêm:
- is_lyrics_request(text) -> bool
- get_lyrics_for_query(query) -> dict | None  (lời bài hát, nếu có)
"""
import logging
import re

from moods import is_music_request, MOODS, mood_query, fold as _fold, MOOD_KEYS  # noqa: F401 (re-export)

LOG = logging.getLogger(__name__)

try:
    from ytmusicapi import YTMusic
except ImportError:  # chưa pip install ytmusicapi
    YTMusic = None
    LOG.warning("Chua cai ytmusicapi. Chay: pip install ytmusicapi")

_yt = None


def _get_client():
    """Singleton YTMusic KHÔNG đăng nhập. Trả None nếu chưa cài thư viện."""
    global _yt
    if _yt is not None:
        return _yt
    if YTMusic is None:
        return None
    try:
        _yt = YTMusic()  # unauthenticated — đủ cho search
        return _yt
    except Exception as exc:  # noqa: BLE001 — khởi tạo client lỗi thì search trả []
        LOG.warning("Khoi tao YTMusic that bai: %s", type(exc).__name__)
        return None


# Từ chung chung: nếu query tách ra chỉ toàn những từ này + từ mood
# thì đó KHÔNG phải tên bài cụ thể, phải để mood xử lý.
_GENERIC_WORDS = {
    "nhac", "music", "bai", "hat", "nghe", "tim", "kiem", "cho", "xin",
    "goi", "y", "mot", "1", "giup", "tim giup", "kiem giup",
}
_GENERIC_QUERIES = {
    "gi", "gi day", "gi vay", "nao", "la gi", "ten gi", "hay", "moi",
}
# "hot nhất / hay nhất / mới nhất / của ..." đứng trước tên bài/nghệ sĩ
# thì bỏ đi, chỉ giữ lại phần tên thật để search cho trúng.
# (Xử lý trong _clean_specific_query bằng chuỗi đã bỏ dấu.)

def _clean_specific_query(query):
    """'hot nhất của Erik' -> 'Erik'; 'bài hay nhất của Sơn Tùng' -> 'Sơn Tùng'.

    FIX: so tiền tố trên chuỗi đã bỏ dấu (fold), vì 'nhất' có dấu
    thì regex 'nhat' không dấu không bao giờ khớp.
    """
    query = query.strip()
    prefixes = (
        "hot nhat ", "hay nhat ", "moi nhat ",
        "noi tieng nhat ", "pho bien nhat ",
        # "kiếm bài có lời là: X" -> chỉ giữ X (đoạn lời cần tìm bài).
        "co loi la ", "co loi ", "loi la ", "loi bai hat ",
    )
    for _ in range(3):
        folded = _fold(query)
        stripped = False
        for prefix in prefixes:
            if folded.startswith(prefix):
                n = len(prefix.strip().split())
                query = " ".join(query.split()[n:]).strip()
                stripped = True
                break
        if not stripped and folded.startswith("cua "):
            query = " ".join(query.split()[1:]).strip()
            stripped = True
        if not stripped:
            break
    return query


def _is_mood_only_query(candidate_folded):
    """True nếu candidate chỉ toàn từ mood/từ chung (vd 'chill', 'nhac buon').

    FIX: xoá các key mood theo CỤM (vd 'khong loi', 'nhac tre') trước
    rồi mới xét phần còn lại. Bản trước tách từng từ đơn nên
    'không lời để học' bị nhận nhầm là tên bài cụ thể.
    """
    if not candidate_folded:
        return True
    if candidate_folded in _GENERIC_QUERIES:
        return True
    remaining = candidate_folded
    for key in sorted(MOOD_KEYS, key=len, reverse=True):
        if key in remaining:
            remaining = remaining.replace(key, " ")
    stopwords = _GENERIC_WORDS | {
        "cua", "de", "hoc", "lam", "viec", "khi", "luc", "cho",
        "nghe", "ngu", "tap", "di", "o", "va", "voi", "den", "toi",
    }
    tokens = remaining.split()
    return not tokens or all(t in stopwords for t in tokens)


def _extract_specific(text):
    """Tách tên bài / nghệ sĩ cụ thể, hoặc None nếu không có."""
    value = re.sub(r"<@!?\d+>", " ", text).strip()
    # FIX: "bài hát: X" -> "bài hát X". Không đổi ':' thì pattern
    # "bài hát" khớp sai thành "hát: X".
    value = re.sub(r"\s*:\s*", " ", value).strip()
    patterns = (
        r"(?:tìm|tim|kiếm|kiem)\s+(?:giúp\s+|giup\s+)?(?:bài\s+hát|bài)?\s*(.+)",
        r"(?:bài\s+hát|song|track|bài)\s+(.+)",
        r"(?:nghe|play|phát|phat)\s+(?:bài\s+hát|bài)?\s*(.+)",
        r"(?:nhạc|music)\s+(?:của\s+)?(.+)",
    )
    for pattern in patterns:
        match = re.search(pattern, value, re.IGNORECASE)
        if match:
            query = match.group(1).strip(" \t\n?!.,:;")
            if not query:
                continue
            query = _clean_specific_query(query)
            if not query:
                continue
            folded_q = _fold(query)
            if folded_q in _GENERIC_QUERIES:
                continue
            # Chỉ là mood ("chill", "nhạc buồn") -> không phải tên cụ thể.
            if _is_mood_only_query(folded_q):
                continue
            return query
    return None


def extract_search_query(text):
    """Trả từ khoá tra nhạc, hoặc None nếu câu chưa đủ rõ.

    Thứ tự: tên cụ thể -> mood -> gợi ý chung.
    """
    value = re.sub(r"<@!?\d+>", " ", text).strip()
    folded = _fold(value)

    # 0) Xin LỜI bài hát: trả phần sau "lời bài hát:" để caller dùng
    # get_lyrics_for_query() thay vì search bài. Bản trước rơi vào
    # pattern "bài hát" và trả ra query 'hát: người...' sai hoàn toàn.
    if "loi bai hat" in folded or "loi nhac" in folded or "lyrics" in folded:
        m = re.search(
            r"(?:lời bài hát|loi bai hat|lyrics)\s*:?\s*(.+)", value, re.IGNORECASE)
        if m:
            q = _clean_specific_query(m.group(1).strip(" \t\n?!.,:;"))
            return q or None
        return None

    # 1) Tên bài / nghệ sĩ cụ thể — ƯU TIÊN, đừng để mood ăn mất.
    specific = _extract_specific(value)
    if specific:
        return specific

    # 2) Câu mô tả tâm trạng/nhu cầu -> tra theo mood.
    mood = mood_query(value)
    if mood:
        return mood

    # 3) Yêu cầu gợi ý chung
    if "goi y" in folded or "recommend" in folded:
        return "Vietnamese pop"

    return None


def is_lyrics_request(text):
    """True nếu user xin LỜI bài hát, không phải xin bài để nghe.

    Spotify search không trả lời được; YouTube Music thì lấy được
    qua get_lyrics_for_query() bên dưới (không phải bài nào cũng có).
    """
    folded = _fold(text)
    return "loi bai hat" in folded or "loi nhac" in folded or "lyrics" in folded


def _artist_name(item):
    artists = item.get("artists")
    if not artists:
        return None
    if isinstance(artists, str):
        return artists
    names = [a.get("name") for a in artists if isinstance(a, dict) and a.get("name")]
    return ", ".join(names) if names else None


def _pick_tracks(items, query, limit=5):
    """Chuẩn hoá kết quả ytmusicapi -> [{'title','artist','url','videoId'}].

    Giữ thứ tự relevance của YouTube Music, chỉ đẩy bài khớp từ khoá
    hơn lên trước khi độ khớp khác nhau.
    """
    # FIX 2026-12-04: bỏ stopword khi chấm điểm. Bản trước tính cả
    # "có/lời/là/vì/yêu/mà/anh" nên bài nào có "Yêu"/"Hiểu" trong tên
    # cũng được đẩy lên đầu, dù không phải bài cần tìm. Nếu sau khi
    # lọc không còn từ đặc trưng nào thì giữ nguyên thứ tự YouTube trả về.
    _STOPWORDS = {
        "co", "loi", "la", "vi", "yeu", "ma", "anh", "em", "cua", "va",
        "toi", "mot", "cai", "nay", "do", "thi", "trong", "voi", "den",
        "cho", "ve", "nguoi", "tinh", "bai", "hat", "nhac",
    }
    keywords = [w for w in _fold(query).split()
                if len(w) > 2 and w not in _STOPWORDS]

    def keyword_score(item):
        hay = _fold((item.get("title") or "") + " " + (_artist_name(item) or ""))
        return sum(1 for k in keywords if k in hay)

    results = []
    seen = set()
    # sorted() ổn định: bài cùng điểm thì giữ đúng thứ tự YouTube trả về.
    for item in sorted(items, key=keyword_score, reverse=True):
        if item.get("resultType") not in (None, "song", "video"):
            continue
        title = item.get("title")
        artist = _artist_name(item)
        video_id = item.get("videoId")
        if not (title and artist and video_id):
            continue
        key = (title.casefold(), artist.casefold())
        if key in seen:
            continue
        seen.add(key)
        results.append({
            "title": title,
            "artist": artist,
            "url": f"https://music.youtube.com/watch?v={video_id}",
            "videoId": video_id,
        })
        if len(results) >= limit:
            break
    return results


def search_songs(query, limit=5):
    """Trả list [{'title','artist','url','videoId'}] từ YouTube Music, hoặc [].

    QUAN TRỌNG cho code gọi nó (ai.py...): khi trả [] thì BÁO
    "không tìm thấy", ĐỪNG để LLM tự bịa ra một bài.
    """
    yt = _get_client()
    if yt is None:
        return []
    items = None
    # FIX 2026-12-04: ytmusicapi thỉnh thoảng ReadTimeout (đã gặp thật
    # khi test), thử lại 1 lần thay vì trả [] ngay.
    for attempt in range(2):
        try:
            items = yt.search(query, filter="songs", limit=10) or []
            break
        except Exception as exc:  # noqa: BLE001 — lỗi mạng / YouTube đổi API
            LOG.warning("[MUSIC] ytmusic search that bai (lan %s): %s",
                        attempt + 1, type(exc).__name__)
            if attempt == 1:
                return []
    if items is None:
        return []
    results = _pick_tracks(items, query, limit=limit)
    LOG.info("[MUSIC] query=%r -> %r", query, results)
    return results


def search_song(query):
    """Giữ để tương thích code cũ: trả 1 bài hay nhất, hoặc None."""
    results = search_songs(query, limit=5)
    return results[0] if results else None


def get_lyrics_for_query(query):
    """Lấy lời bài hát cho query (vd 'người đừng lặng im đến thế').

    Trả {'title','artist','url','lyrics','source'} hoặc None nếu
    không tìm thấy bài / bài đó không có lời trên YouTube Music.
    Cách lấy: search -> get_watch_playlist(videoId) lấy browseId
    lyrics (MPLYt...) -> get_lyrics(browseId).
    """
    yt = _get_client()
    if yt is None:
        return None
    results = search_songs(query, limit=3)
    if not results:
        return None
    for track in results:
        try:
            watch = yt.get_watch_playlist(videoId=track["videoId"]) or {}
            lyrics_id = watch.get("lyrics")
            if not lyrics_id:
                tracks = watch.get("tracks") or []
                if tracks:
                    lyrics_id = tracks[0].get("lyrics")
            if not lyrics_id:
                continue
            data = yt.get_lyrics(lyrics_id) or {}
            lyrics = data.get("lyrics")
            if not lyrics:
                continue
            return {
                "title": track["title"],
                "artist": track["artist"],
                "url": track["url"],
                "lyrics": lyrics,
                "source": data.get("source"),
            }
        except Exception as exc:  # noqa: BLE001 — bài không có lời / API đổi
            LOG.warning("[MUSIC] lay lyrics that bai: %s", type(exc).__name__)
            continue
    return None
