"""Run inside bot_discord after stopping the bot. Preserve current customizations."""
import ast
from datetime import datetime
from pathlib import Path
import shutil


def patched_ai(source):
    if 'from discord_identity import identity_prompt' in source:
        return source
    replacements = {
        'def build_messages(text, history):': 'def build_messages(text, history, identity_context=""):',
        "    current = {'role': 'user', 'content': text}":
            "    messages[0]['content'] += identity_context\n    current = {'role': 'user', 'content': text}",
        "'messages': build_messages(text, history),":
            "'messages': build_messages(text, history, identity_prompt(conversation)),",
    }
    for old, new in replacements.items():
        if source.count(old) != 1:
            raise ValueError('ai.py khac cau truc du kien. Chua sua file; gui thong bao nay de kiem tra.')
        source = source.replace(old, new, 1)
    return 'from discord_identity import identity_prompt\n' + source


def patched_bot(source):
    if 'from discord_identity import soften_status' in source:
        return source
    old = '    async def safe_reply(self, message, text):\n'
    if source.count(old) != 1:
        raise ValueError('discord_bot.py khac cau truc du kien. Chua sua file.')
    return 'from discord_identity import soften_status\n' + source.replace(
        old, old + '        text = soften_status(message.author.id, text)\n', 1)


def main():
    base = Path(__file__).resolve().parent
    updates = {}
    for name, patcher in [('ai.py', patched_ai), ('discord_bot.py', patched_bot)]:
        path = base / name
        source = path.read_text(encoding='utf-8-sig')
        updated = patcher(source)
        ast.parse(updated)
        if source != updated:
            updates[path] = updated
    ast.parse((base / 'discord_identity.py').read_text(encoding='utf-8-sig'))
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    for path in updates:
        shutil.copy2(path, path.with_name(path.name + '.backup-' + stamp))
    for path, updated in updates.items():
        path.write_text(updated, encoding='utf-8')
    print('Da cai nhan dien Shadow: 921439249704812654. Chay lai python discord_bot.py')


if __name__ == '__main__':
    main()
