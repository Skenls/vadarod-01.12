"""Deterministic intent fixtures for tests of the bank and HTTP flow."""

import re

from backend.chat import CONFIRMATION_REPLIES, EXPENSE, REPEAT


def is_explanation(message):
    return bool(re.match(r"\s*(?:почему\b|объясни\b|как (?:ты|это|получилось)\b)", message.casefold()))


def is_payment_status_question(message):
    query = message.strip().casefold()
    return bool(re.fullmatch(
        r"(?:(?:какой )?статус (?:моего )?(?:плат[её]жа|перевода)"
        r"|деньги (?:уже )?у получателя"
        r"|(?:дош[её]л|прош[её]л|исполнен|зачислен) (?:ли )?плат[её]ж"
        r"|плат[её]ж (?:уже )?(?:дош[её]л|прош[её]л|исполнен|зачислен)"
        r"|(?:получатель|контрагент) (?:уже )?получил (?:плат[её]ж|деньги))[?!.]*",
        query,
    ))


def _intent(message):
    if re.search(r"сколько\s+(?:денег\s+)?остан|хватит\s+ли|прогноз|остаток\s+после", message) or re.search(
        rf"сколько\b.*\bможно\b.*\b(?:{EXPENSE})\b", message,
    ):
        return "forecast"
    if re.search(r"баланс|сколько\s+(?:денег|на\s+сч[её]те|сейчас\s+на\s+сч[её]те)|доступно.*сч[её]т", message):
        return "balance"
    if re.search(r"^(?:пожалуйста[, ]+)?(?:найди|покажи|отыщи|посмотри)|(?:история|последн[а-я]+\s+плат[её]ж)", message):
        if not re.search(REPEAT, message):
            return "find_transactions"
    if re.search(rf"\b(?:{REPEAT})\b", message):
        return "history"
    if re.search(rf"\b(?:{EXPENSE}|новый плат[её]ж|подготовь плат[её]ж)\b", message):
        return "saved_recipient"
    return None


def classify_message(url, message, *, pending_intent=None, **kwargs):
    query = message.strip().casefold()
    if query.strip(".!") in CONFIRMATION_REPLIES:
        return "confirmation"
    if is_explanation(query):
        return "explain"
    if is_payment_status_question(query):
        return "payment_status"
    return _intent(query) or ("continue" if pending_intent else "unknown")
