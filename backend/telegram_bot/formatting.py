"""Conversione Markdown (output del coach) → HTML Telegram, e invio a blocchi."""
import html
import logging
import re

from telegram.error import BadRequest

log = logging.getLogger(__name__)
MAX_LEN = 3800


def md_to_tg_html(text: str) -> str:
    out = html.escape(text, quote=False)
    out = re.sub(r"^#{1,6}\s*(.+)$", r"<b>\1</b>", out, flags=re.M)
    out = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out)
    out = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", out)
    out = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", out)
    out = re.sub(r"^\s*[-*]\s+", "• ", out, flags=re.M)
    return out


def chunks(text: str, size: int = MAX_LEN) -> list[str]:
    parts, cur = [], ""
    for para in text.split("\n"):
        if len(cur) + len(para) + 1 > size and cur:
            parts.append(cur)
            cur = ""
        while len(para) > size:
            parts.append(para[:size])
            para = para[size:]
        cur = f"{cur}\n{para}" if cur else para
    if cur:
        parts.append(cur)
    return parts or [""]


async def send_markdown(bot, chat_id, text: str, reply_markup=None) -> None:
    pieces = chunks(text)
    for i, piece in enumerate(pieces):
        markup = reply_markup if i == len(pieces) - 1 else None
        try:
            await bot.send_message(chat_id, md_to_tg_html(piece), parse_mode="HTML", reply_markup=markup)
        except BadRequest:
            log.debug("HTML non valido, invio come testo semplice")
            await bot.send_message(chat_id, piece, reply_markup=markup)
