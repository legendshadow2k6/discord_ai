# Discord AI Bot

Bot Discord tích hợp AI trò chuyện và tìm nhạc thật:
- Chat bằng LLM local (Ollama) với trí nhớ hội thoại, tính cách và quan hệ riêng theo từng người dùng, lưu bằng SQLite
- Tìm nhạc thật qua YouTube Music (ytmusicapi) theo tên bài, nghệ sĩ, tâm trạng hoặc đoạn lời bài hát — kết quả lấy từ nguồn thật thay vì để mô hình tự bịa tên bài
- Lấy lời bài hát trực tiếp từ YouTube Music

## Chạy thử
pip install -r requirements_discord.txt
# Cần Ollama đang chạy local với model tương ứng, và Discord bot token đặt trong biến môi trường/.env (không commit token lên repo)
python discord_bot.py

## Cấu trúc chính
- `discord_bot.py` — điểm vào của bot
- `ai.py` — xử lý hội thoại và điều phối tìm nhạc
- `music.py` / `moods.py` — tách ý định tìm nhạc, tra YouTube Music
- `memory.py` / `relationships.py` — trí nhớ và quan hệ người dùng
