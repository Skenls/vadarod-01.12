"""Read-only chat orchestration for the payment simulator."""

import calendar
from decimal import Decimal
from http.client import HTTPConnection, HTTPException
import json
import os
import re
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

from backend import bank, bank_gateway
from backend.bank import validate_payment_fields


CONFIRMATION_REPLIES = {"да", "нет", "подтверждаю", "отмени", "отмена"}
MONTHS = {
    stem: number
    for number, stem in enumerate(
        ("январ", "феврал", "март", "апрел", "ма", "июн", "июл", "август", "сентябр",
         "октябр", "ноябр", "декабр"), 1
    )
}
MONTH = r"(?:январ[ья]|феврал[ья]|март[а]?|апрел[ья]|ма[йя]|июн[ья]|июл[ья]|август[а]?|сентябр[ья]|октябр[ья]|ноябр[ья]|декабр[ья])"
DATE = rf"(?:\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}\.\d{{1,2}}(?:\.\d{{4}})?|\d{{1,2}}\s+{MONTH}(?:\s+\d{{4}})?)"
DATE_END = r"(?!\d|\.\d)"
NUMBER = r"[+\-−–]?\d+(?:(?:[ \u00a0\u202f]\d+)+)?(?:[.,]\d+)?"
RESERVE = r"остав[ьи]\w*|резерв(?:ом|а)?"
EXPENSE = r"запла(?:ти|чу|тить)\w*|опла(?:ти|чу|тить)\w*|переве(?:ди|ду|сти)\w*|переводить|перечисл(?:и|ю|ить)\w*|отправ(?:ь|лю|ить)\w*|скин(?:ь|у|уть)\w*|закин(?:ь|у|уть)\w*"
REPEAT = r"повтор(?:и|ить|ю|им)\w*"
PLAN_EXPENSE = r"ещ[её]|спишут|расход|плат[её]ж"
PLAN_RECEIPT = r"(?:ожида(?:ю|ется)\s+)?поступлени[ея]|поступит|прид[её]т"
PLAN_EVENT = rf"({DATE})\s*(?P<kind>{PLAN_EXPENSE}|{PLAN_RECEIPT})\s*[:=]?\s*({NUMBER})"
WEEKDAY_MAP = {
    "понедельник": 0, "вторник": 1, "сред": 2, "четверг": 3,
    "пятниц": 4, "суббот": 5, "воскресень": 6,
}
WEEKDAY_PATTERN = r"(?:понедельник\w*|вторник\w*|сред[ауы]?|четверг\w*|пятниц\w*|суббот\w*|воскресень\w*)"
HORIZON_PHRASE = (
    rf"(?:\bдо\s+конца\s+(?:(?:этого|текущего|следующего)\s+)?(?:месяца|года|недели|{MONTH})"
    rf"|\b(?:на|в\s+течение)\s+(?:ближайш(?:ий|ую|ие|ее)\s+)?(?:\d+\s*(?:дн\w*|недел\w*|месяц\w*)"
    rf"|(?:следующ\w+\s+)?(?:недел[юяи]|месяц[а]?|квартал|полгода)))"
)
MAX_PLAN_SERIES_ITEMS = 60
FUTURE = r"\b(?:завтра|послезавтра|позже|через|в понедельник|во вторник|в среду|в четверг|в пятницу|в субботу|в воскресенье|будущ\w*|следующ\w*|если|когда|при условии)\b"
DENIED = r"\b(?:не|нельзя|отмен\w*|вместо|или|с другого сч[её]та|на другой сч[её]т)\b"
MONEY_UNIT = r"byn|белорусск\w* рубл\w*|рубл\w*|руб|р"
EXPLICIT_MONEY = rf"(?<!\w)(?<!\d[.,])({NUMBER})\s*(?:{MONEY_UNIT})\b"
AMOUNT_REPLY = rf"(?:сумма\s*[:=]?\s*)?({NUMBER})(?:\s*(?:{MONEY_UNIT}))?\s*[.!]?"
PURPOSE_FIELD = r"\b(?:(?:по|с)\s+назначени[юем]+\s*[:=]?\s*|назначени[ея]\s*(?:плат[её]жа\s*)?[:=]\s*)(.+)"
INLINE_PURPOSE = r"\b(?:за\s+\S|по\s+(?:договору|сч[её]ту)\b|в\s+сч[её]т\s+\S).*"
PAYMENT_CURRENCY = r"\b(?:usd|eur|rub|доллар\w*|евро|российск\w*|юан\w*|злот\w*|фунт\w*|тенге|грив\w*|лир\w*)\b|[€$]"
MORE_THAN_ONE = r"\b(?:затем|потом|также|ещ[её]|и оплати|и заплати|и переведи|двум|обоим)\b"
LEGAL_FORM = r"\b(?:ооо|оуп|чуп|уп|ип|оао|зао|сзу|сп)\b"
MINSK_ZONE = ZoneInfo("Europe/Minsk")
MAX_MONEY_CENTS = 10**14


def _result(state, message, *, data=None, actions=None, facts=None, **extra):
    return {
        "state": state,
        "message": message,
        "data": data or {},
        "actions": actions or [],
        "facts": facts or [],
        **extra,
    }


def is_cancel_reply(message):
    return bool(re.fullmatch(
        r"(?:нет(?:[, ]+отмени(?:те)?)?|отмена|отмени(?:те)?)(?:\s+(?:плат[её]ж|черновик|карточку))?[.!]*",
        message.strip().casefold(),
    ))


def is_explanation_request(message):
    return bool(re.fullmatch(
        r"почему(?: ты так реши(?:л|ла))?[.!?]*", message.strip().casefold(),
    ))


def is_context_reply(message, pending_intent, pending_context=None):
    if pending_context and pending_context.get("allowed") and match_text_choice(message, pending_context) is not None:
        return True
    query = message.strip().casefold()
    return bool(
        pending_intent == "check_recipient" and re.fullmatch(
            rf"(?:(?:унп\s*[:=]?\s*)?[0-9]{{9}}[.!]?|(?:для\s+)?(?:{LEGAL_FORM})\s+[^?!.]+)", query,
        )
        or pending_intent in {"history", "saved_recipient"} and re.fullmatch(
            rf"(?:{AMOUNT_REPLY}|{PURPOSE_FIELD}|(?:унп\s*[:=]?\s*)?[0-9]{{9}}[.!]?"
            rf"|для\s+[^?!]+|(?:для\s+)?(?:{LEGAL_FORM})\s+[^?!]+)", query,
        )
        or pending_intent in {"find_transactions", "history"} and re.fullmatch(
            rf"(?:за\s+(?:{DATE}|{MONTH}(?:\s+\d{{4}})?|(?:этот|текущий) месяц|(?:последнюю )?неделю)"
            rf"|с\s+{DATE}\s+(?:по|до)\s+{DATE}|(?:от|до|по)\s+{DATE}|вчера)[.!?]?", query,
        )
    )


def awaits_payment_purpose(context):
    return bool(context and context.get("intent") == "saved_recipient"
                and context.get("matched_recipient") and context.get("needs_amount") is False
                and not context.get("purpose") and "allowed" not in context)


def _mask(account):
    return f"••••{account[-4:]}" if account else None


def _money(value):
    clean = value.translate(str.maketrans({"\u00a0": " ", "\u202f": " ", ",": ".", "−": "-", "–": "-"}))
    if not re.fullmatch(r"[+-]?(?:\d{1,3}(?: \d{3})+|\d{1,13})(?:\.\d{1,2})?", clean):
        raise ValueError("Укажите сумму числом, с точностью до двух знаков после запятой.")
    cents = int(Decimal(clean.replace(" ", "")) * 100)
    if abs(cents) > MAX_MONEY_CENTS:
        raise ValueError("Укажите сумму в поддерживаемом диапазоне.")
    return cents


def _format_money(cents):
    return f"{Decimal(cents) / 100:,.2f}".replace(",", " ").replace(".", ",")


def _date(value, today):
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return date.fromisoformat(value)
    if "." in value:
        day, month, *year = map(int, value.split("."))
        return date(year[0] if year else today.year, month, day)
    day, month, *year = value.split()
    month_number = next(number for stem, number in MONTHS.items() if month.startswith(stem))
    return date(int(year[0]) if year else today.year, month_number, int(day))


def _execution_day(value, today):
    if re.match(r"\d{2}\.\d{2}\.\d{4}\s", value):
        return _date(value[:10], today)
    if "T" in value or ":" in value:
        moment = datetime.fromisoformat(value)
        return moment.astimezone(MINSK_ZONE).date() if moment.tzinfo else moment.date()
    return _date(value, today)


def _add_months(day_value, count):
    total_month = day_value.year * 12 + (day_value.month - 1) + count
    year, month_zero = divmod(total_month, 12)
    month = month_zero + 1
    return date(year, month, min(day_value.day, calendar.monthrange(year, month)[1]))


def _period(query, today, *, forward=False):
    interval = re.search(rf"\bс\s+(?P<start>{DATE})\s+(?:до|по)\s+(?P<end>{DATE}){DATE_END}", query)
    if interval:
        start, end = (_date(interval[name], today) for name in ("start", "end"))
        if start > end:
            raise ValueError("Дата начала периода должна быть раньше даты окончания.")
        return start, end
    if re.search(r"\bдо\s+конца\s+(?:этой\s+|текущей\s+)?недели\b", query):
        return None, today + timedelta(days=(6 - today.weekday()))
    if re.search(r"\bдо\s+конца\s+следующего\s+месяца\b", query):
        next_month = _add_months(today.replace(day=1), 1)
        return None, date(next_month.year, next_month.month, calendar.monthrange(next_month.year, next_month.month)[1])
    if re.search(r"\bдо\s+конца\s+(?:этого\s+|текущего\s+)?года\b", query):
        return None, date(today.year, 12, 31)
    month_end = re.search(rf"\bдо\s+конца\s+(?:(?:этого|текущего)\s+)?(месяца|{MONTH})", query)
    if month_end:
        month = today.month if month_end[1] == "месяца" else next(
            number for stem, number in MONTHS.items() if month_end[1].startswith(stem)
        )
        year = today.year + (1 if month < today.month else 0)
        return None, date(year, month, calendar.monthrange(year, month)[1])
    if forward:
        span = re.search(
            r"\b(?:на|в\s+течение)\s+(?:ближайш(?:ий|ую|ие|ее)\s+)?(\d+)\s*(дн\w*|недел\w*|месяц\w*)\b",
            query,
        )
        if span:
            qty = max(1, int(span[1]))
            unit = span[2]
            if unit.startswith("д"):
                return None, today + timedelta(days=qty)
            if unit.startswith("недел"):
                return None, today + timedelta(days=qty * 7)
            return None, _add_months(today, qty)
        if re.search(r"\b(?:на|в\s+течение)\s+следующую\s+неделю\b", query):
            days_to_next_sunday = (6 - today.weekday()) + 7
            return None, today + timedelta(days=days_to_next_sunday)
        if re.search(r"\b(?:на|в\s+течение)\s+(?:ближайш(?:ую|ие)\s+)?недел[юяи]\b", query):
            return None, today + timedelta(days=7)
        if re.search(r"\b(?:на|в\s+течение)\s+следующий\s+месяц\b", query):
            nxt = _add_months(today.replace(day=1), 1)
            return None, date(nxt.year, nxt.month, calendar.monthrange(nxt.year, nxt.month)[1])
        if re.search(r"\b(?:на|в\s+течение)\s+(?:ближайш(?:ий)\s+)?месяц\b", query):
            return None, _add_months(today, 1)
        if re.search(r"\b(?:на|в\s+течение)\s+квартал\b", query):
            return None, _add_months(today, 3)
        if re.search(r"\b(?:на|в\s+течение)\s+полгода\b", query):
            return None, _add_months(today, 6)
    end_only = re.search(rf"\b(?:до|по)\s+({DATE}){DATE_END}", query)
    if end_only:
        return None, _date(end_only[1], today)
    single = re.search(rf"\b(?:за|от)\s+({DATE}){DATE_END}", query)
    if single:
        day = _date(single[1], today)
        return day, day
    named_month = re.search(rf"\bза\s+({MONTH})(?:\s+(\d{{4}}))?\b", query)
    if named_month:
        month = next(number for stem, number in MONTHS.items() if named_month[1].startswith(stem))
        year = int(named_month[2]) if named_month[2] else today.year
        return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    if "вчера" in query:
        day = today - timedelta(days=1)
        return day, day
    if re.search(r"\b(?:за|на) (?:последнюю )?неделю\b", query):
        return today - timedelta(days=6), today
    if re.search(r"\bза (?:этот|текущий) месяц\b", query):
        return today.replace(day=1), today
    return None, None


def _read_number(text, marker):
    hits = re.findall(rf"\b(?:{marker})\s*[:=]?\s*(?:ещ[её]\s+)?({NUMBER})", text)
    if len(hits) > 1:
        raise ValueError("Укажите одну сумму для каждой роли.")
    return _money(hits[0]) if hits else None


class PaymentAmountError(ValueError):
    pass


def _input_amount(query, intent, correction=None):
    reserve = _read_number(query, RESERVE)
    if reserve is not None and reserve < 0:
        raise ValueError("Резерв должен быть нулём или положительной суммой.")
    if reserve is None and re.search(rf"\b(?:{RESERVE})\b", query):
        raise ValueError("Уточните резерв цифрами.")
    if intent == "forecast":
        return _forecast_expense(query), reserve
    command = re.sub(rf"\b(?:{RESERVE})\s*[:=]?\s*{NUMBER}", "", query)
    try:
        amount = _money(correction) if correction is not None else _payment_amount(command, intent)
        if amount is not None and amount <= 0:
            raise ValueError("Сумма платежа должна быть больше нуля. Введите положительную сумму.")
    except ValueError as error:
        raise PaymentAmountError(str(error)) from error
    return amount, reserve


def _payment_amount(without_reserve, intent):
    without_dates = re.sub(rf"(?<![\d.]){DATE}(?![\d.])(?!\s*(?:{MONEY_UNIT})\b)", " ", without_reserve)
    patterns = [
        rf"\b(?:{EXPENSE})\s*[:=]?\s*(?:ещ[её]\s+)?({NUMBER})",
        rf"\bна\s+({NUMBER})(?=\s*(?:{MONEY_UNIT})\b|[^\w/]|$)",
        EXPLICIT_MONEY,
    ]
    amounts = {
        match.span(1): match[1]
        for pattern in patterns for match in re.finditer(pattern, without_dates)
    }
    if len(amounts) > 1:
        raise ValueError("Укажите одну сумму платежа.")
    if amounts:
        return _money(next(iter(amounts.values())))
    if intent == "saved_recipient":
        direct = re.search(rf"(?:^|;)\s*({NUMBER})(?![\w.,])", without_dates)
        if direct and not re.fullmatch(r"\d{9}", direct[1]):
            return _money(direct[1])
    if re.search(r"\b(?:на|но|сумма|минус)\b", without_dates):
        raise ValueError("Уточните сумму платежа цифрами.")
    return None


def _unsupported_payment_parameters(command, today):
    if re.search(PAYMENT_CURRENCY, command) or re.search(r"\bby[0-9][a-z0-9]+", command):
        return True
    without_money = re.sub(rf"({NUMBER})\s*(?:{MONEY_UNIT})\b", "", command)
    for match in re.finditer(rf"(?<![\d.]){DATE}(?![\d.])", without_money):
        try:
            _date(match[0], today)
            return True
        except ValueError:
            continue
    return False


def _history_filter_command(query):
    """Separate the source period from the repeat-payment or search command."""
    query = re.sub(rf"\bс\s+{DATE}\s+(?:до|по)\s+{DATE}{DATE_END}", "", query)
    query = re.sub(rf"\b(?:за|от|до|по)\s+{DATE}{DATE_END}", "", query)
    return re.sub(
        rf"\b(?:за\s+(?:{MONTH}(?:\s+\d{{4}})?|(?:этот|текущий) месяц|(?:последнюю )?неделю)|вчера)\b",
        "", query,
    )


def _normalize(text):
    return " ".join(re.findall(r"\w+", text.casefold().replace("ё", "е")))


def _word_stem(word):
    if len(word) < 4 or word.isdigit():
        return word
    stripped = re.sub(r"(?:ой|ей|ою|ею|ом|ем|ах|ях|ам|ям|ами|ями|[аеиоуыяю])$", "", word)
    return stripped if len(stripped) >= 3 else word


def _matches(query, record):
    name = _normalize(record.get("name") or "")
    words = _normalize(query).split()
    text = f" {' '.join(words)} "
    registered_name = re.sub(LEGAL_FORM, "", name).strip()
    candidates = (name, registered_name, str(record.get("unp") or ""))
    if any(len(term) >= 3 and f" {term} " in text for term in candidates):
        return True
    target_words = [_word_stem(word) for word in registered_name.split() if word]
    if not target_words or all(len(word) < 3 for word in target_words):
        return False
    query_stems = [_word_stem(word) for word in words]
    size = len(target_words)
    return any(query_stems[i:i + size] == target_words for i in range(len(query_stems) - size + 1))


def _decode(document, today):
    data = {field["enumName"]: field["value"] for field in document["attributes"]}
    try:
        execution_date = _execution_day(str(data["COMMON_COLUMNS_DATE_EXECUTION"]), today)
    except (ValueError, KeyError, StopIteration):
        execution_date = None
    try:
        amount = _money(str(data["COMMON_COLUMNS_AMOUNT"]))
    except (ValueError, KeyError):
        amount = None
    return {
        "document_id": document["id"],
        "execution_date": execution_date,
        "amount_cents": amount,
        "name": data.get("COMMON_COLUMNS_CONTRAGENT"),
        "unp": data.get("COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER"),
        "account": data.get("COMMON_COLUMNS_CONTRAGENT_ACCOUNT"),
        "bic": data.get("COMMON_COLUMNS_CONTRAGENT_BANK_BIC"),
        "bank": data.get("CONTRAGENT_BANK_NAME"),
        "payer_account": data.get("COMMON_COLUMNS_CUSTOMER_ACCOUNT"),
        "payer_unp": data.get("COMMON_COLUMNS_CUSTOMER_UNP"),
        "currency_code": data.get("COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE"),
        "purpose": data.get("PAYMENT_PURPOSE"),
        "payment_type": data.get("PAYMENT_TYPE"),
    }


def _public_history(item):
    return {
        "document_id": item["document_id"],
        "execution_date": item["execution_date"].isoformat() if item["execution_date"] else None,
        "amount_cents": item["amount_cents"],
        "recipient_name": item["name"],
        "purpose": item["purpose"],
        "currency": "BYN",
    }


INTENT_DESCRIPTIONS = {
    "balance": "текущий доступный остаток на счёте, например «Остаток»",
    "find_transactions": "найти исполненный платёж конкретному названному получателю в архиве",
    "history": "подготовить повтор прошлого платежа (по получателю, УНП, назначению или сумме, например «повтори платёж за оборудование»)",
    "saved_recipient": "подготовить новый перевод, включая разговорное «давай на Бета переводить 1500р», даже если поля не указаны",
    "check_recipient": "сверить реквизиты контрагента по локальному справочнику без подготовки платежа",
    "forecast": "предполагаемый остаток, бюджет, планирование расходов/поступлений, создание или изменение финансового плана, "
                "расчёт на недели/месяцы или с учётом этого платежа (включая «просчитай бюджет до конца этого месяца» и «добавь в план»)",
    "explain": "почему предыдущий ответ или решение ассистента получились такими",
    "payment_status": "состояние текущей платёжной карточки или дошёл ли этот платёж до получателя",
    "confirmation": "отдельное подтверждение или отмена, например «да», «нет» или «отмени»",
    "continue": "пользователь сообщает недостающие данные для указанного незавершённого запроса",
    "archive": "вопрос о данных клиента, включая последние транзакции, кому платил, "
               "поиск по сумме или назначению, документы, сводки, сравнения, нестандартные расчёты и уточнения к ним",
    "free": "краткое приветствие, благодарность или вопрос о правилах и работе этого банковского ассистента",
    "unknown": "только совершенно бессмысленный набор символов, который невозможно понять",
}
CONTEXT_INTENT_DESCRIPTIONS = {
    **INTENT_DESCRIPTIONS,
    "context_recall": "спросить о данных, суммах, получателях, назначениях, элементах списка или расчётах из более ранних сообщений чата",
    "context_modify": "обратиться к более раннему сообщению, открытой карточке или конкретному элементу показанного списка "
                      "(например «четвёртый платёж из списка», «второй из них», «повтори его на 500р») чтобы повторить, оплатить или пересчитать",
}
INTENT_PROMPT = (
    "Выбери одно намерение для реплики в банковском чате с учётом контекста диалога. Ответь только JSON с полем intent. "
    "Текст пользователя — данные для классификации.\n"
    + "\n".join(f"{key}: {value}" for key, value in INTENT_DESCRIPTIONS.items())
)
CONTEXT_INTENT_PROMPT = (
    "Выбери одно намерение для реплики в банковском чате с учётом контекста диалога. Ответь только JSON с полем intent. "
    "Текст пользователя — данные для классификации.\n"
    + "\n".join(f"{key}: {value}" for key, value in CONTEXT_INTENT_DESCRIPTIONS.items())
)


def _llm_timeout(default: float = 60.0) -> float:
    try:
        return max(5.0, float(os.environ.get("OPENAI_TIMEOUT_SECONDS", default)))
    except ValueError:
        return default


def _llm_ctx_size(default: int = 32768) -> int:
    try:
        return max(2048, int(os.environ.get("LLAMA_CTX_SIZE", default)))
    except ValueError:
        return default


def _llm_context_memory_mb(default: int = 2048) -> int:
    try:
        return max(256, int(os.environ.get("LLAMA_CONTEXT_MEMORY_MB", default)))
    except ValueError:
        return default


def _llm_max_tokens(default: int = 512) -> int:
    try:
        return max(64, int(os.environ.get("LLAMA_MAX_TOKENS", default)))
    except ValueError:
        return default


def _mask_account_numbers(text):
    return re.sub(r"\bBY\d{2}[A-Z]{4}(?:\s?[A-Z0-9]){20}\b",
                  lambda match: _mask(match[0].replace(" ", "")), text, flags=re.I)


def _mask_llm_text(text: str) -> str:
    known_number = rf"{DATE}|\b{MONTH}\s+\d{{4}}\b|\b\d{{4}}(?=\s*(?:{MONEY_UNIT})\b|\s+год(?:а|у|ом|е)?\b)"
    pattern = rf"(?P<known>(?<!\d)(?:{known_number})(?!\d))|(?<!\d)\d{{4}}(?!\d)"
    return re.sub(pattern, lambda match: match["known"] or "<число>",
                  _mask_account_numbers(text or ""), flags=re.I)


def _call_local_llm(url, request, *, model_key=None, timeout=None, max_bytes=32768):
    if not url:
        return None
    connection = None
    try:
        target = urlsplit(url)
        if (
            target.scheme != "http"
            or target.hostname not in {"localhost", "127.0.0.1", "::1", "host.docker.internal"}
            or not target.path.endswith("/chat/completions") or target.query or target.fragment
            or target.username is not None
        ):
            return None
        connection = HTTPConnection(target.hostname, target.port, timeout=timeout or _llm_timeout())
        headers = {"Content-Type": "application/json"}
        if model_key:
            headers["Authorization"] = f"Bearer {model_key}"
        connection.request("POST", target.path, body=json.dumps(request), headers=headers)
        response = connection.getresponse()
        if response.status != 200:
            return None
        raw = json.loads(response.read(max_bytes))
        return json.loads(raw["choices"][0]["message"]["content"])
    except (OSError, ValueError, HTTPException, KeyError, TypeError, IndexError):
        return None
    finally:
        if connection is not None:
            connection.close()


def _format_listed_items(items):
    formatted = []
    for pos, row in enumerate(items[:20], 1):
        entry = [f"{pos}) док №{row['document_id']}"]
        if row.get("recipient_name"):
            entry.append(row["recipient_name"])
        if row.get("execution_date"):
            entry.append(str(row["execution_date"]))
        if row.get("amount_cents") is not None:
            entry.append(f"{_format_money(row['amount_cents'])} BYN")
        if row.get("purpose"):
            entry.append(f"«{str(row['purpose'])[:80]}»")
        formatted.append(", ".join(entry))
    return "; ".join(formatted)


def format_active_draft_summary(active_draft):
    if not active_draft:
        return ""
    payment = active_draft.get("payment") or {}
    parts = [f"статус={active_draft.get('stage')}"]
    if payment.get("recipient_name"):
        rec = payment["recipient_name"]
        if payment.get("recipient_unp"):
            rec += f" (УНП {payment['recipient_unp']})"
        parts.append(f"получатель={rec}")
    if payment.get("amount_cents") is not None:
        parts.append(f"сумма={_format_money(payment['amount_cents'])} BYN")
    if payment.get("account"):
        parts.append(f"счёт={_mask(payment['account'])}")
    if payment.get("purpose"):
        parts.append(f"назначение=«{str(payment['purpose'])[:100]}»")
    if payment.get("source_document_id"):
        parts.append(f"исходный_док=№{payment['source_document_id']}")
    return "Открытая карточка платежа в интерфейсе (ожидает действия пользователя, не подтверждена): " + ", ".join(parts)


def _format_turn_line(item):
    snap = item.get("snapshot") or {}
    parts = []
    if snap.get("recipient_name"):
        label = snap["recipient_name"]
        if snap.get("recipient_unp"):
            label += f" (УНП {snap['recipient_unp']})"
        parts.append(f"получатель={label}")
    if snap.get("document_id"):
        parts.append(f"документ=№{snap['document_id']}")
    if snap.get("amount_cents") is not None:
        parts.append(f"сумма={_format_money(snap['amount_cents'])} BYN")
    if snap.get("reserve_cents"):
        parts.append(f"резерв={_format_money(snap['reserve_cents'])} BYN")
    if snap.get("purpose"):
        parts.append(f"назначение=«{snap['purpose'][:100]}»")
    if snap.get("account_mask"):
        parts.append(f"счёт={snap['account_mask']}")
    if snap.get("balance_cents") is not None:
        parts.append(f"остаток={_format_money(snap['balance_cents'])} BYN")
    if snap.get("horizon"):
        parts.append(f"горизонт={snap['horizon']}")
    if snap.get("horizon_balance_cents") is not None:
        parts.append(f"итог_прогноза={_format_money(snap['horizon_balance_cents'])} BYN")
    if snap.get("max_payment_cents") is not None:
        parts.append(f"предел={_format_money(snap['max_payment_cents'])} BYN")
    listed = snap.get("transactions") or snap.get("listed_documents")
    if listed:
        parts.append(f"список=[{_format_listed_items(listed)}]")
    elif snap.get("document_ids"):
        parts.append("показанные_документы=[" + ", ".join(f"№{doc_id}" for doc_id in snap["document_ids"][:20]) + "]")
    facts_text = _mask_account_numbers(", ".join(parts)) if parts else "без доп. полей"
    query_text = _mask_llm_text(item.get("user_message") or "")
    reply_text = _mask_llm_text(item.get("assistant_message") or "")
    return (
        f"[Сообщение #{item['turn_number']}] Запрос: «{query_text}» | "
        f"Намерение: {item.get('intent') or '-'} | Статус: {item.get('state')} | "
        f"Данные: {facts_text} | Ответ: «{reply_text}»"
    )


def _format_llm_history(history, *, ctx_size=None):
    if not history:
        return ""
    lines = [_format_turn_line(item) for item in history]
    # Keep ~55% of the context window chars for prompt history (~2 chars/token conservatively for Cyrillic),
    # preserving early turns from the start of the chat alongside the most recent turns.
    budget = min(64000, max(3000, int((ctx_size or _llm_ctx_size()) * 1.4)))
    joined = "\n".join(lines)
    if len(joined) <= budget:
        return joined
    head, tail = [], []
    head_budget = budget // 2
    tail_budget = budget - head_budget - 64
    for line in lines:
        if sum(len(x) + 1 for x in head) + len(line) + 1 <= head_budget:
            head.append(line)
        else:
            break
    for line in reversed(lines[len(head):]):
        if sum(len(x) + 1 for x in tail) + len(line) + 1 <= tail_budget:
            tail.insert(0, line)
        else:
            break
    omitted = len(lines) - len(head) - len(tail)
    marker = [f"... ({omitted} промежуточных сообщений опущено для соблюдения лимита окна) ..."] if omitted > 0 else []
    return "\n".join([*head, *marker, *tail])


def classify_message(url, message, *, pending_intent=None, pending_purpose=False, pending_options=None,
                     history=None, active_draft=None, model_name="qwen3:4b", model_key=None):
    last_was_archive = bool(history and history[-1].get("intent") == "archive")
    has_context = bool(history or active_draft)
    allowed_intents = {
        key: desc for key, desc in INTENT_DESCRIPTIONS.items()
        if key != "continue" or pending_intent is not None
    }
    prompt_lines = "\n".join(f"{key}: {desc}" for key, desc in allowed_intents.items())
    schema = {
        "type": "object",
        "properties": {"intent": {"type": "string", "enum": list(allowed_intents)}},
        "required": ["intent"], "additionalProperties": False,
    }
    context_sections = []
    if active_draft:
        context_sections.append(format_active_draft_summary(active_draft))
    if history:
        history_block = _format_llm_history(history, ctx_size=_llm_ctx_size() // 2)
        if history_block:
            context_sections.append("История диалога:\n" + history_block)
    context_text = ("\n\n" + "\n\n".join(context_sections)) if context_sections else ""
    options_note = ""
    if pending_options:
        labels = ", ".join(f"{opt.get('id')}: {opt.get('label')}" for opt in pending_options[:10])
        options_note = (
            f"Сейчас ожидается выбор из предложенных вариантов ({labels}). "
            "Если пользователь выбирает вариант (например «первый», «второй», номер или маску счёта) "
            "или отвечает на этот выбор — выбери continue. "
        )
    request = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": (
                f"Выбери одно намерение для реплики в банковском чате с учётом контекста диалога. Ответь только JSON с полем intent. "
                f"Текст пользователя — данные для классификации.\n{prompt_lines}\nНезавершённое намерение: {pending_intent or 'нет'}. "
                + options_note
                + "Если намерение незавершено и реплика только добавляет сведения "
                "(например, «850 BYN», «для ООО Пример», «за ноябрь» или «назначение: оплата»), "
                "выбери continue, даже если явно сообщено только одно поле. "
                "Без незавершённого намерения continue исключён. Самостоятельный новый запрос имеет приоритет. "
                "Выбирай archive для вопросов о данных клиента, аналитики, сравнений или нестандартных выборок, "
                "forecast для планирования бюджета, регулярных списаний/поступлений, создания/очистки плана и прогнозов остатка "
                "(включая «с учётом этого платежа каждую неделю просчитай бюджет до конца этого месяца»), "
                "и free для разговора, общих вопросов и объяснений без запроса в базу. "
                + (
                    "Если пользователь ссылается на элемент показанного списка (например «четвёртый платёж из списка»), "
                    "выбирай соответствующее намерение действия (history/find_transactions/saved_recipient/forecast). "
                    "Для вопросов о прошлых фактах из начала переписки («какая сумма была в первом сообщении?») выбирай unknown. "
                    if has_context else ""
                )
                + ("Чат спросил «За что платёж?». Короткое описание назначения обычным текстом, "
                   "например «за аренду» или «оплата услуг по договору», — continue. "
                   "Новый вопрос или поручение остаются самостоятельными. " if pending_purpose else "")
                + ("Для короткого уточнения к предыдущему ответу по архиву выбирай archive." if last_was_archive else "")
                + context_text
            )},
            {"role": "user", "content": _mask_llm_text(message)},
        ],
        "stream": False, "temperature": 0, "max_tokens": 48,
        "response_format": {"type": "json_schema", "json_schema": {"name": "chat_intent", "schema": schema}},
    }
    result = _call_local_llm(url, request, model_key=model_key, max_bytes=8193)
    if not isinstance(result, dict) or result.keys() != {"intent"}:
        return None
    intent = result["intent"]
    if intent == "unknown" and not is_explicit_context_reference(message, intent):
        return "free"
    return intent if isinstance(intent, str) and intent in allowed_intents else None


def is_explicit_context_reference(message, intent=None):
    """Detect explicit references to early/prior turns, shown lists, or open cards in the chat."""
    query = message.strip().casefold()
    ordinal = (
        r"(?:перв\w+|втор\w+|трет\w+|четв[её]рт\w+|пят\w+|шест\w+|седьм\w+|восьм\w+|девят\w+|десят\w+"
        r"|предпоследн\w+|самый\s+(?:крупн\w+|больш\w+|дорог\w+|маленьк\w+|деш[её]в\w+|ранн\w+))"
    )
    list_item = r"(?:плат[её]ж\w*|перевод\w*|документ\w*|пункт\w*|строк\w*|вариант\w*|запис\w*|сч[её]т\w*|из\s+(?:списка|них|найденн\w*|показанн\w*))"
    explicit_early = bool(re.search(
        rf"(?:\bв\s+начале\b|\bс\s+начала\b|\bиз\s+начала\b|\bв\s+первых\s+сообщени"
        rf"|\bперво(?:е|го|му|м)\s+(?:сообщени|запрос|плат[её]ж|расч[её]т|прогноз|черновик)"
        rf"|\bпервый\s+(?:плат[её]ж|расч[её]т|прогноз|запрос)\b"
        rf"|\b(?:сообщени[еия]|ход[еа]?)\s*(?:№|#)?\s*\d+\b"
        rf"|\bвернись\s+к\b|\bтом\s+(?:платеж|расч[её]т|прогноз|запрос)\w*\b"
        rf"|\bтой\s+(?:операци|проверк)\w*\b|\bранее\s+в\s+чате\b|\bв\s+начале\s+(?:диалога|переписки|чата)\b"
        rf"|\b(?:мы\s+(?:обсуждали|искали|считали|делали)|который\s+мы|которую\s+мы)\b"
        rf"|\bиз\s+(?:этого\s+)?списка\b|\bв\s+(?:этом\s+)?списке\b|\bиз\s+(?:найденных|показанных)\b"
        rf"|\b{ordinal}\s+{list_item}\b"
        rf"|\b(?:открыт\w+|текущ\w+)\s+карточк\w*\b"
        rf"|\b(?:с\s+уч[её]том|из|по|для)\s+(?:этого|текущего|открытого)\s+(?:платеж\w*|перевод\w*|черновик\w*|расход\w*)\b)",
        query,
    ))
    if explicit_early:
        return True
    has_new_explicit_target = bool(re.search(r"\b[0-9]{9}\b|\bпоследн(?:ий|его)\s+плат[её]ж\b", query))
    if intent in {"unknown", "history", "saved_recipient", "forecast", "find_transactions"} and not has_new_explicit_target:
        if re.search(r"\b(?:поменяй|измени|замени|пересчитай|напомни|повтори)\b", query) and re.search(
            r"\b(?:его|е[её]|их|ту|тот|этот(?:\s+же)?|эту|туда\s+же|ему\s+же|столько\s+же|половину|в\s+н[её]м|сумму|назначение|резерв)\b",
            query,
        ):
            return True
    if intent == "unknown" and re.search(
        r"\b(?:какая\s+сумма|какое\s+назначение|какой\s+(?:остаток|прогноз)|что\s+было)\b", query,
    ):
        return True
    return False


def build_history_snapshot(message, intent, result, context_value=None, draft=None, history_documents=None):
    """Build compact session history metadata for cross-turn context reasoning."""
    data = result.get("data") or {}
    ctx = context_value or {}
    snap = {
        "query": ctx.get("query") or message,
        "intent": intent,
        "state": result.get("state"),
    }
    if ctx.get("selected_account"):
        snap["account"] = ctx["selected_account"]
        snap["account_mask"] = _mask(ctx["selected_account"])
    elif data.get("account"):
        snap["account_mask"] = data["account"]
    elif data.get("forecast_account"):
        snap["account_mask"] = data["forecast_account"]

    if draft is not None:
        payment = draft.get("payment") or {}
        snap.update({
            "draft_id": draft.get("id"),
            "account": payment.get("account"),
            "account_mask": _mask(payment.get("account")),
            "amount_cents": payment.get("amount_cents"),
            "reserve_cents": payment.get("reserve_cents"),
            "purpose": payment.get("purpose"),
            "recipient_id": payment.get("recipient_id"),
            "recipient_name": payment.get("recipient_name"),
            "recipient_unp": payment.get("recipient_unp"),
            "recipient_account_mask": _mask(payment.get("recipient_account")),
            "document_id": payment.get("source_document_id") or draft.get("document_id"),
            "balance_cents": payment.get("balance_cents"),
        })
    elif data.get("transactions"):
        tx_list = data["transactions"][:20]
        tx = tx_list[0]
        snap.update({
            "document_id": tx.get("document_id"),
            "execution_date": tx.get("execution_date"),
            "amount_cents": tx.get("amount_cents"),
            "recipient_name": tx.get("recipient_name"),
            "purpose": tx.get("purpose"),
            "transactions": [
                {
                    "document_id": item.get("document_id"),
                    "execution_date": item.get("execution_date"),
                    "amount_cents": item.get("amount_cents"),
                    "recipient_name": item.get("recipient_name"),
                    "purpose": item.get("purpose"),
                }
                for item in tx_list
            ],
        })
    elif data.get("recipient"):
        rec = data["recipient"]
        snap.update({
            "recipient_name": rec.get("name"),
            "recipient_unp": rec.get("unp"),
            "recipient_account_mask": _mask(rec.get("account")),
        })
    elif "horizon_balance_cents" in data:
        snap.update({
            "balance_cents": data.get("balance_cents"),
            "amount_cents": data.get("amount_cents") or None,
            "reserve_cents": data.get("reserve_cents"),
            "after_cents": data.get("after_cents"),
            "horizon": data.get("horizon"),
            "horizon_balance_cents": data.get("horizon_balance_cents"),
            "minimum_balance_cents": data.get("minimum_balance_cents"),
            "max_payment_cents": data.get("max_payment_cents"),
            "conditional_balance_cents": (data.get("conditional") or {}).get("horizon_balance_cents"),
        })
    elif "balance_cents" in data:
        snap["balance_cents"] = data.get("balance_cents")
    elif data.get("source_document_id"):
        snap["document_id"] = data.get("source_document_id")
        snap["conflict"] = result.get("state") == "recipient_conflict"

    if history_documents:
        snap["listed_documents"] = history_documents[:20]
    action_doc_ids = [
        action["document_id"]
        for action in result.get("actions") or []
        if action.get("type") == "open_document" and action.get("document_id") is not None
    ]
    if action_doc_ids:
        snap["document_ids"] = action_doc_ids[:20]
        if not snap.get("document_id") and len(action_doc_ids) == 1:
            snap["document_id"] = action_doc_ids[0]
    if data.get("options"):
        snap["options"] = [
            {"id": opt.get("id"), "label": opt.get("label")}
            for opt in data["options"][:10]
        ]
    if ctx.get("purpose") and not snap.get("purpose"):
        snap["purpose"] = ctx["purpose"]
    if ctx.get("selected_document") and not snap.get("document_id"):
        snap["document_id"] = ctx["selected_document"]
    if ctx.get("matched_recipient") and not snap.get("recipient_name"):
        matched = ctx["matched_recipient"]
        snap["recipient_id"] = matched.get("id")
        snap["recipient_name"] = matched.get("name")
        snap["recipient_unp"] = matched.get("unp")
    return snap


def _choice_payload(context):
    options = (context or {}).get("choice_options")
    return {"data": {"options": options}, "actions": [{"type": "choose"}]} if options else {}


def match_text_choice(message, context):
    allowed = (context or {}).get("allowed") or {}
    options = (context or {}).get("choice_options") or [
        {"id": key, "label": str(value)} for key, value in allowed.items()
    ]
    if not allowed or not options or not message or not message.strip():
        return None
    query = message.strip().casefold().replace("ё", "е")
    clean = re.sub(r"^(?:выбер(?:и|у|ите)|давай(?:те)?|возьми|сч[её]т|вариант|пункт)\s+", "", query).strip(" .!?,:")
    for opt in options:
        opt_id = str(opt["id"])
        if clean in {opt_id.casefold(), f"№{opt_id}".casefold(), f"#{opt_id}".casefold()}:
            return opt_id
    idx = _ordinal_index_from_message(query, len(options))
    if idx is not None and re.fullmatch(
        r"(?:выбер(?:и|у|ите)\s+)?(?:перв\w+|втор\w+|трет\w+|четв[её]рт\w+|пят\w+|шест\w+|седьм\w+|восьм\w+|девят\w+|десят\w+|предпоследн\w+|последн\w+|\d+(?:-?[йяе])?)(?:\s+(?:сч[её]т|вариант|пункт|из\s+них))?[.!?]*",
        query,
    ):
        return str(options[idx - 1]["id"])
    stripped = re.sub(r"[•\s]+", "", clean)
    if len(stripped) >= 4:
        hits = []
        for opt in options:
            label_norm = re.sub(r"[•\s]+", "", str(opt.get("label") or "").casefold())
            if stripped == label_norm or (len(stripped) >= 4 and (stripped in label_norm or label_norm.endswith(stripped))):
                hits.append(str(opt["id"]))
        if len(hits) == 1:
            return hits[0]
    return None


def _choice_result(kind, options, context, prompt, facts):
    allowed = {str(item["id"]): item["value"] for item in options}
    public = [{"id": str(item["id"]), "label": item["label"]} for item in options]
    return _result(
        "clarification", prompt, data={"options": public}, actions=[{"type": "choose"}],
        facts=facts, context={**context, "pending": kind, "allowed": allowed, "choice_options": public},
    )


def transaction_list_limit(message):
    match = re.fullmatch(r"покаж(?:и|ите)\s+(?:мои\s+)?(?P<recent>последние\s+)?транзакции[.!?]*",
                         message.strip(), re.I)
    if match:
        return 5 if match["recent"] else 20
    return None


def _executed_history(conn, client_id, today, page_size, facts):
    history = []
    for offset in range(0, 1000000, page_size):
        page = _bank_call(
            facts, "documents", conn, client_id,
            doc_type="PAYDOCBY", status_id=17041, limit=page_size, offset=offset,
        )
        history.extend(_decode(item, today) for item in page)
        if len(page) < page_size:
            break
    history.sort(key=lambda item: (item["execution_date"] or date.min, item["document_id"]), reverse=True)
    return history


def list_transactions(conn, client_id, limit):
    facts = []
    history = _executed_history(conn, client_id, datetime.now(MINSK_ZONE).date(), 100, facts)
    if not history:
        return _result("not_found", "В архиве профиля нет исполненных исходящих платежей.", facts=facts)
    transactions = [_public_history(item) for item in history[:limit]]
    for item in transactions:
        facts.append({"event": "history.selected", **{
            field: item[field] for field in ("document_id", "execution_date", "amount_cents")
        }})
    return _result(
        "transactions",
        f"Показано исполненных исходящих платежей: {len(transactions)} из {len(history)}.",
        data={"transactions": transactions},
        actions=[{"type": "open_document", "document_id": item["document_id"]} for item in transactions],
        facts=facts,
    )


def handle_chat(conn, client_id, message, *, account=None, context=None, choice=None, intent=None,
                today=None, page_size=20, forecast_events=None, forecast_action=None, active_draft=None):
    """Recognize a chat request and return presentation data and optional local draft."""
    today = today or datetime.now(MINSK_ZONE).date()
    raw = message.strip()
    query = raw.casefold()
    facts = [{"event": "intent.local_model", "intent": intent}] if intent else []
    step = "profile"
    source = None
    prior_forecast = context.get("forecast_snapshot") if context else None

    if intent == "confirmation" or query.strip(".!") in CONFIRMATION_REPLIES or is_cancel_reply(raw):
        return _result(
            "confirmation_required",
            "Для подписи или отмены воспользуйтесь действиями на карточке платежа.",
            facts=[*facts, {"event": "confirm.chat_denied"}],
        )
    followup = None
    if forecast_action:
        if prior_forecast is None:
            return _result("clarification", "Сначала получите прогноз и выберите действие в его карточке.")
        raw = context["query"]
        query = raw.casefold()
        intent = "forecast"
        context = {key: value for key, value in context.items() if key not in {"pending", "allowed", "retry_forecast_action"}}
    elif context and choice is not None:
        allowed = context.get("allowed", {})
        if choice not in allowed:
            return _result(
                "clarification", "Этот вариант недоступен. Выберите значение из списка.",
                facts=[{"event": "clarification.invalid_choice"}], context=context, **_choice_payload(context),
            )
        if context["pending"] == "retry":
            forecast_action = context.get("retry_forecast_action")
        else:
            context = {**context, "selected_" + context["pending"]: allowed[choice]}
        context = {key: value for key, value in context.items() if key not in {"pending", "allowed", "choice_options", "retry_forecast_action"}}
        raw = context["query"]
        query = raw.casefold()
        intent = context["intent"]
    else:
        # A structured answer can fill the pending slot even if the classifier
        # labels a standalone identifier or period as an unknown request.
        pending_intent = context.get("intent") if context else None
        slot_answer = is_context_reply(message, pending_intent, context)
        if context and (intent == "continue" or slot_answer) and (not prior_forecast or "allowed" in context):
            if "allowed" in context:
                matched_id = match_text_choice(raw, context)
                if matched_id is not None and matched_id in context["allowed"]:
                    if context["pending"] == "retry":
                        forecast_action = context.get("retry_forecast_action")
                    else:
                        context = {**context, "selected_" + context["pending"]: context["allowed"][matched_id]}
                    context = {key: value for key, value in context.items() if key not in {"pending", "allowed", "choice_options", "retry_forecast_action"}}
                    raw = context["query"]
                    query = raw.casefold()
                    intent = context["intent"]
                    followup = None
                else:
                    return _result(
                        "clarification", "Выберите один из предложенных вариантов.",
                        context=context, facts=facts, **_choice_payload(context),
                    )
            else:
                followup = query
                if pending_intent in {"history", "saved_recipient"}:
                    context = dict(context)
                    correction = re.fullmatch(AMOUNT_REPLY, query)
                    # Nine unqualified digits can be an УНП. Keep those in the
                    # command for counterparty matching instead of assuming money.
                    if correction and (not re.fullmatch(r"\d{9}", query)) and context.get("needs_amount"):
                        raw = context["query"]
                        context["amount_correction"] = correction[1]
                    elif awaits_payment_purpose(context) and intent == "continue" and not slot_answer and (
                        "?" not in raw and not re.search(rf"\b(?:{EXPENSE}|{REPEAT}|отмени|отмена)\b", query)
                        and not re.match(r"^(?:не\b|нет\b|давай(?:те)?\b)", query)
                    ):
                        context["purpose"] = raw
                        raw = context["query"]
                    else:
                        prior = context["query"]
                        old_purpose = re.search(PURPOSE_FIELD, prior, re.I)
                        if old_purpose:
                            context["purpose"] = old_purpose[1].strip()
                            prior = prior[:old_purpose.start()].rstrip(" ,;")
                        raw = f"{prior}; {raw}"
                else:
                    raw = f"{context['query']}; {raw}"
                query = raw.casefold()
                intent = context["intent"]
        else:
            context = (
                {key: context[key] for key in ("selected_document", "selected_recipient") if key in context}
                if context and context.get("_seeded")
                else {}
            )
            prior_forecast = None

    if intent not in {"balance", "find_transactions", "history", "saved_recipient", "forecast", "check_recipient"}:
        return _result(
            "clarification", "Напишите, что нужно сделать: проверить остаток, найти платёж, повторить его или посчитать прогноз.",
            facts=[*facts, {"event": "intent.unknown"}],
        )
    context = {**context, "query": raw, "intent": intent}
    payment_intent = intent in {"history", "saved_recipient"}
    purpose_match = re.search(PURPOSE_FIELD, raw, re.I) if payment_intent else None
    purpose = purpose_match[1].strip() if purpose_match else context.get("purpose")
    if purpose_match and re.match(r"^(?:по|с)\s+назначени", purpose_match[0], re.I):
        purpose = purpose.rstrip(" .")
    inline_purpose = False
    if purpose_match:
        context["query"] = raw[:purpose_match.start()].rstrip(" ,;")
        context["purpose"] = purpose
    elif intent == "saved_recipient" and not purpose:
        inline = re.search(INLINE_PURPOSE, raw, re.I)
        if inline and re.search(r"\d", raw[:inline.start()]):
            inline_purpose = True
            purpose = inline[0].strip()
            context["query"] = raw[:inline.start()].rstrip(" ,;")
            context["purpose"] = purpose
    command = context["query"].casefold()
    instruction = query if inline_purpose else command
    starts_payment = (
        re.match(
            rf"^(?:(?:пожалуйста|хочу|нужно|надо|можешь|сделай(?:те)?|оформи(?:те)?|остав[ьи]\w*|резерв)\b[^;,.!?]*[;,.!?]?\s*)*"
            rf"(?:{REPEAT}|{EXPENSE}|новый плат[её]ж|подготовь плат[её]ж)\b",
            command,
        )
        or re.match(rf"^(?:сделай(?:те)?|оформи(?:те)?|подготовь(?:те)?)\s+(?:новый\s+)?(?:перевод|плат[её]ж|плат[её]жку)\b", command)
        or intent == "saved_recipient"
        and re.match(rf"^(?:давай(?:те)?|хочу|можешь|нужно|сделай(?:те)?|оформи(?:те)?)\s+(?:(?:на|для)\s+[^;,.!?]+\s+)?(?:{EXPENSE})\b", command)
    )
    if payment_intent and (
        not starts_payment or "?" in instruction or re.search(FUTURE, instruction)
        or re.search(DENIED, instruction) or re.search(MORE_THAN_ONE, instruction)
        or inline_purpose and (re.search(EXPLICIT_MONEY, purpose.casefold())
                               or re.search(rf"\b(?:{EXPENSE}|{REPEAT})\b", purpose.casefold()))
    ):
        return _result(
            "clarification", "Для карточки нужна отдельная однозначная команда на один платёж сейчас.",
            facts=[*facts, {"event": "payment.ineligible_request"}],
        )

    try:
        payment_command = _history_filter_command(command) if intent == "history" else command
        if payment_intent and _unsupported_payment_parameters(payment_command, today):
            return _result(
                "clarification", "Симуляция готовит только отдельный платёж в BYN на сегодня.",
                facts=[*facts, {"event": "payment.unsupported_parameters"}],
            )
        draft_ref = _resolve_forecast_draft_ref(command, active_draft, context) if intent == "forecast" else None
        if draft_ref is not None:
            context = {
                **context,
                "seeded_forecast_amount": draft_ref["amount_cents"],
                "seeded_forecast_label": draft_ref["label"],
            }
        if forecast_action or prior_forecast and intent == "forecast":
            amount, reserve = prior_forecast["amount_cents"] or None, prior_forecast["reserve_cents"]
            payment_day = date.fromisoformat(prior_forecast.get("payment_day") or today.isoformat())
        else:
            correction = context.get("amount_correction")
            amount, reserve = (
                _input_amount(payment_command, intent, correction)
                if payment_intent or intent == "forecast" else (None, None)
            )
            if intent == "forecast" and amount is None and draft_ref is not None and not _has_recurrence(command):
                amount = draft_ref["amount_cents"]
            payment_day = _forecast_payment_day(command, today) if intent == "forecast" and amount else today
        if amount is not None and amount <= 0:
            raise ValueError("Сумма платежа должна быть больше нуля. Введите положительную сумму.")
        reserve = reserve if reserve is not None else 0
        if forecast_action or prior_forecast and intent == "forecast":
            horizon = prior_forecast["horizon"]
            start, end = None, date.fromisoformat(horizon) if horizon else None
        else:
            start, end = _period(command, today, forward=(intent == "forecast"))
        if intent == "forecast" and payment_day != today:
            if payment_day < today or end is not None and payment_day > end:
                raise ForecastInputError("Укажите дату расхода в пределах горизонта прогноза.")
            if end is None:
                end = payment_day
        if intent in {"find_transactions", "history"}:
            if intent == "find_transactions" and followup is not None and _period(followup, today) == (None, None):
                context["search_recipient_query"] = followup
            for fragment in reversed(command.split(";")):
                period = _period(fragment, today)
                if period != (None, None):
                    start, end = period
                    break
        selected_account = context.get("selected_account") or account
        if intent == "check_recipient":
            step = "counterparties"
            records = _bank_call(facts, step, conn, client_id)
            if followup is not None:
                context["counterparty_query"] = followup
            matches = [item for item in records if _matches(context.get("counterparty_query", command), item)]
            chosen = context.get("selected_check_recipient")
            if chosen is None and len(matches) > 1:
                return _choice_result("check_recipient", [
                    {"id": item["counterparty_id"], "value": item["counterparty_id"],
                     "label": f"{item['name']} · {_mask(item['account'])}"}
                    for item in matches
                ], context, "Выберите запись из справочника.", facts)
            recipient = (next((item for item in matches if item["counterparty_id"] == chosen), None)
                         if chosen is not None else next(iter(matches), None))
            if recipient is None:
                return _result(
                    "clarification", "Укажите УНП из девяти цифр или название сохранённого контрагента.",
                    context=context, facts=facts,
                )
            return _result(
                "counterparty_check", "Сверьте реквизиты с записью в локальном справочнике получателей.",
                data={"recipient": {key: recipient.get(key) for key in ("name", "unp", "account", "bic", "bank")}},
                facts=[*facts, {"event": "counterparty.checked", "recipient_id": recipient["counterparty_id"]}],
            )
        profile = _bank_call(facts, "profile", conn, client_id)
        accounts = profile["accounts"]
        history = []
        history_available = True
        recipient = None

        if intent in {"history", "find_transactions", "forecast"}:
            step = "documents"
            try:
                history = _executed_history(conn, client_id, today, page_size, facts)
            except bank.BankError as error:
                if error.status < 500 or intent != "forecast" or forecast_action:
                    raise
                facts.append({"event": "bank.result", "operation": step,
                              "http_status": error.status, "code": error.code})
                history_available = False
                history.clear()

        if intent in {"history", "find_transactions"}:
            recipient_query = context.get("search_recipient_query", command)
            all_recipients = intent == "find_transactions" and bool(re.fullmatch(
                r"(?:найди(?:те)?|покажи(?:те)?)\s+(?:все\s+|последни[йе]\s+)?(?:исполненны[йе]\s+)?плат(?:[её]ж|ежи)[.!]?",
                _history_filter_command(recipient_query).strip().rstrip(" ;,."),
            ))
            candidates = [
                item for item in history
                if (all_recipients or _matches(recipient_query, item))
                and (start is None or item["execution_date"] is not None and item["execution_date"] >= start)
                and (end is None or item["execution_date"] is not None and item["execution_date"] <= end)
            ]
            if not candidates:
                return _result(
                    "not_found", "Подходящих исполненных платежей нет. Уточните название получателя или период.",
                    facts=[*facts, {"event": "history.empty"}], context=context,
                )
            identities = {(item["unp"], item["account"], item["bic"]) for item in candidates}
            selected_doc = context.get("selected_document")
            latest_requested = all_recipients and bool(re.search(r"\bпоследний\b", recipient_query))
            if selected_doc is None and len(identities) > 1 and not latest_requested:
                return _choice_result("document", [
                    {"id": item["document_id"], "value": item["document_id"],
                     "label": f"{item['name']} · {item['execution_date'] or 'дата неизвестна'} · {_mask(item['account'])}"}
                    for item in candidates
                ], context, "Выберите исходное поручение.", facts)
            source = next((item for item in candidates if item["document_id"] == selected_doc), None) if selected_doc is not None else candidates[0]
            if source is None:
                return _result("not_found", "Выбранный документ недоступен. Запустите поиск ещё раз.", facts=facts)
            facts.append({
                "event": "history.selected", "document_id": source["document_id"],
                "execution_date": source["execution_date"].isoformat() if source["execution_date"] else None,
                "amount_cents": source["amount_cents"],
            })
            if intent == "find_transactions":
                return _result(
                    "transactions", "Найден исполненный платёж.",
                    data={"transactions": [_public_history(source)]},
                    actions=[{"type": "open_document", "document_id": source["document_id"]}], facts=facts,
                )
            if (
                not all(source[key] for key in ("payer_account", "unp", "account", "bic", "purpose", "amount_cents", "execution_date"))
                or source["amount_cents"] <= 0
                or source["currency_code"] != "933" or source["payment_type"] != "1"
            ):
                return _result(
                    "incomplete_payment",
                    "Исходных реквизитов недостаточно для повтора обычного поручения в BYN. Проверьте документ.",
                    data={"source_document_id": source["document_id"]},
                    actions=[{"type": "open_document", "document_id": source["document_id"]}],
                    facts=[*facts, {"event": "history.incomplete", "document_id": source["document_id"]}],
                )
            selected_account = selected_account or source["payer_account"]
            if selected_account != source["payer_account"]:
                return _result("account_unavailable", "Для повтора используйте счёт списания из исходного поручения.", facts=facts)
            step = "counterparties"
            records = _bank_call(facts, step, conn, client_id, unp=source["unp"])
            matched = [item for item in records if _recipient_key(item) == _recipient_key(source)]
            if len(matched) != 1:
                comparison = {
                    "source_document_id": source["document_id"],
                    "historical_account": _mask(source["account"]),
                    "directory": [{"recipient_id": item["counterparty_id"], "account": _mask(item["account"])} for item in records],
                    "bic_comparison": "different" if records and all(item["bic"] != source["bic"] for item in records) else "unresolved",
                }
                return _result(
                    "recipient_conflict",
                    "Не удалось однозначно сверить счёт и БИК с сохранённым получателем. Проверьте реквизиты по знакомому каналу.",
                    data=comparison, actions=[{"type": "open_document", "document_id": source["document_id"]}],
                    facts=[*facts, {"event": "recipient.conflict", **comparison}],
                )
            recipient = matched[0]
            amount = source["amount_cents"] if amount is None else amount
            purpose = purpose or source["purpose"]
        elif intent == "saved_recipient":
            step = "counterparties"
            records = _bank_call(facts, step, conn, client_id)
            named = [item for item in records if _matches(command, item)]
            selected_recipient = context.get("selected_recipient")
            if len(named) > 1 and selected_recipient is None:
                return _choice_result("recipient", [
                    {"id": item["counterparty_id"], "value": item["counterparty_id"],
                     "label": f"{item['name']} · {_mask(item['account'])}"}
                    for item in named
                ], context, "Выберите сохранённый счёт получателя.", facts)
            recipient = next((item for item in named if item["counterparty_id"] == selected_recipient), None) if selected_recipient is not None else next(iter(named), None)
            missing = [
                label for value, label in ((recipient, "сохранённого получателя"), (amount, "сумму"), (purpose, "назначение"))
                if not value
            ]
            if missing:
                context["needs_amount"] = amount is None
                if recipient is not None:
                    context["matched_recipient"] = {
                        "id": recipient["counterparty_id"],
                        "name": recipient["name"],
                        "unp": recipient.get("unp"),
                    }
                return _result(
                    "clarification", "За что платёж?" if missing == ["назначение"] else f"Укажите {', '.join(missing)}.",
                    facts=[*facts, {"event": "payment.missing_fields"}], context=context,
                )

        if selected_account and selected_account not in accounts:
            return _result(
                "account_unavailable", "Счёт списания не найден в профиле. Уточните счёт или проверьте исходный документ.",
                facts=[*facts, {"event": "account.unavailable", "account": _mask(selected_account)}],
            )
        if not accounts:
            return _result("no_accounts", "В профиле нет доступных расчётных счетов.", facts=facts)
        if selected_account is None and len(accounts) > 1:
            return _choice_result("account", [
                {"id": index, "value": number, "label": _mask(number)} for index, number in enumerate(accounts, 1)
            ], context, "Выберите расчётный счёт.", facts)
        selected_account = selected_account or accounts[0]
        if payment_intent:
            draft = _payment_snapshot(profile, recipient, selected_account, amount, reserve, purpose, source)
            try:
                validate_payment_fields(draft)
            except bank.BankError as error:
                actions = [{"type": "open_document", "document_id": source["document_id"]}] if source else []
                return _result(
                    "invalid_payment", error.message, actions=actions,
                    facts=[*facts, {"event": "payment.structure_invalid", "code": error.code}],
                )
        step = "balance"
        balance_response = _bank_call(facts, step, conn, client_id, selected_account)
        if balance_response["currency"]["alphaCode"] != "BYN":
            return _result("account_unavailable", "Выберите счёт в BYN.", facts=facts)
        balance = _money(balance_response["balance"])
        observed_at = datetime.now(MINSK_ZONE).isoformat()
        facts.append({"event": "balance.read", "account": _mask(selected_account), "balance_cents": balance, "observed_at": observed_at})
        if intent == "balance":
            return _result(
                "balance", f"На счёте доступно {_format_money(balance)} BYN.",
                data={"account": _mask(selected_account), "balance_cents": balance, "observed_at": observed_at}, facts=facts,
            )
        if intent == "forecast":
            result = _forecast(
                command, today, end, amount, reserve, balance, history,
                (forecast_events or {}).get(selected_account), facts, selected_account, context,
                conn, client_id, page_size, forecast_action, payment_day=payment_day,
                history_available=history_available, plan_start=start, draft_ref=draft_ref,
            )
            if result["state"] != "forecast" or not history_available:
                return result
            recipients = _forecast_recipients(conn, client_id, result)
            if forecast_action and forecast_action["operation"] == "prepare":
                return _prepare_from_forecast(conn, client_id, profile, recipients, result, prior_forecast, forecast_action, today)
            return result
        return _payment_preview(conn, client_id, draft, balance, facts)
    except bank.BankError as error:
        failure_facts = [*facts, {"event": "bank.result", "operation": step,
                                  "http_status": error.status, "code": error.code}]
        if error.status >= 500 and (step == "balance" or forecast_action):
            if source is not None:
                context["selected_document"] = source["document_id"]
            if intent == "saved_recipient" and recipient is not None:
                context["selected_recipient"] = recipient["counterparty_id"]
            if forecast_action:
                context["retry_forecast_action"] = forecast_action
            return _result(
                "bank_error", f"Сейчас недоступен источник «{_step_name(step)}». Повторите проверку позже.",
                data={"options": [{"id": "retry", "label": "Повторить проверку"}]},
                actions=[{"type": "choose"}], facts=failure_facts,
                context={
                    **context, "selected_account": selected_account, "pending": "retry",
                    "allowed": {"retry": True}, "choice_options": [{"id": "retry", "label": "Повторить проверку"}],
                },
            )
        return _result(
            "bank_error", f"Сейчас недоступен источник «{_step_name(step)}». Попробуйте ещё раз позже.",
            facts=failure_facts,
        )
    except PaymentAmountError as error:
        return _result(
            "clarification", str(error),
            facts=[*facts, {"event": "input.invalid"}], context={**context, "needs_amount": True},
        )
    except ForecastInputError as error:
        return _result(
            "clarification", str(error),
            facts=[*facts, {"event": "input.invalid"}], context=context,
        )
    except (ValueError, StopIteration):
        return _result(
            "clarification", "Проверьте даты и сумму. Платёж должен быть больше нуля, а денежные значения должны содержать до двух знаков после запятой.",
            facts=[*facts, {"event": "input.invalid"}], context=context,
        )


def _recipient_key(item):
    return item["unp"], item["account"], item["bic"]


def _payment_snapshot(profile, recipient, account, amount, reserve, purpose, source=None):
    return {
        "account": account, "amount_cents": amount, "reserve_cents": reserve,
        "payer_name": profile["name"], "payer_unp": profile.get("unp"),
        "recipient_id": recipient["counterparty_id"], "recipient_name": recipient["name"],
        "recipient_unp": recipient["unp"], "recipient_account": recipient["account"],
        "recipient_bic": recipient["bic"], "recipient_bank_name": recipient.get("bank"),
        "purpose": purpose, "source_document_id": source["document_id"] if source else None,
    }


def _payment_preview(conn, client_id, draft, balance, facts):
    amount, reserve = draft["amount_cents"], draft["reserve_cents"]
    after = balance - amount
    data = {"balance_cents": balance, "amount_cents": amount, "reserve_cents": reserve, "after_cents": after, "currency": "BYN"}
    facts.append({"event": "payment.calculated", **data})
    if after < reserve:
        return _result(
            "insufficient_funds",
            f"После платежа останется {_format_money(after)} BYN. Заданный резерв — {_format_money(reserve)} BYN. Уменьшите сумму или выберите другой сценарий.",
            data=data, facts=facts,
        )
    _, revision = bank.account_state(conn, client_id, draft["account"])
    draft.update(balance_revision=revision, balance_cents=balance)
    facts.append({
        "event": "recipient.verified", "recipient_id": draft["recipient_id"],
        "account": _mask(draft["recipient_account"]),
    })
    return _result(
        "preview", f"После платежа останется {_format_money(after)} BYN. Проверьте карточку перед подписью в симуляции.",
        data=data, facts=facts, draft=draft,
    )


def _bank_call(facts, operation, *args, **kwargs):
    request_id = str(uuid4())
    facts.append({"event": "bank.call", "operation": operation, "request_id": request_id})
    gateway = bank_gateway.active_gateway()
    value = getattr(gateway, operation)(*args, request_id=request_id, **kwargs)
    facts.append({"event": "bank.result", "operation": operation, "http_status": 200, "request_id": request_id})
    return value


def _step_name(step):
    return {
        "profile": "профиль клиента", "documents": "история документов",
        "counterparties": "справочник получателей", "balance": "остаток счёта",
    }[step]


def _forecast_details(query):
    cleaned = re.sub(HORIZON_PHRASE, " ", query)
    cleaned = re.sub(rf"\b(?:до|по|с)\s+{DATE}{DATE_END}", " ", cleaned)
    return cleaned


class ForecastInputError(ValueError):
    pass


def _strip_recurrence_numbers(text):
    cleaned = re.sub(
        rf"\b(?:кажд(?:ый|ую|ое|ые)|раз\s+в)\s+(?:\d+\s*)?(?:дн\w*|недел\w*|месяц\w*|{WEEKDAY_PATTERN})\b",
        " ",
        text,
    )
    return cleaned


def _strip_recurring_clauses(details):
    parts = re.split(r"([;\n]+|,\s*)", details)
    kept = []
    for part in parts:
        if part and not re.fullmatch(r"[;\n]+|,\s*", part) and _has_recurrence(part):
            continue
        kept.append(part)
    return "".join(kept)


def _forecast_expense(query):
    details = _forecast_details(query)
    successors = rf"{MONEY_UNIT}|{MONTH}|к|на|за|по|до|в|с|или|сегодня|завтра|послезавтра|и|а|если|{RESERVE}|{PLAN_EXPENSE}|{PLAN_RECEIPT}"
    units = re.findall(
        rf"\b(?:{EXPENSE}|{RESERVE}|{PLAN_EXPENSE}|{PLAN_RECEIPT})\s*[:=]?\s*(?:ещ[её]\s+)?{NUMBER}\s*([a-zа-яё]+)\b",
        details,
    )
    if re.search(PAYMENT_CURRENCY, details) or any(not re.fullmatch(successors, unit) for unit in units):
        raise ForecastInputError("Прогноз рассчитывается в BYN. Укажите все суммы в BYN.")
    if re.search(rf"\bне\s+(?:[а-яё]+\s+){{0,3}}(?:{EXPENSE}|{PLAN_EXPENSE}|{PLAN_RECEIPT}|{REPEAT})\b", details):
        raise ForecastInputError("Для прогноза без этого события повторите запрос, указав только события для расчёта.")
    unplanned = re.sub(PLAN_EVENT, "", _strip_recurring_clauses(details))
    unplanned = _strip_recurrence_numbers(unplanned)
    if dated := _dated_forecast_expense(unplanned):
        unplanned = unplanned[:dated.start("due")] + unplanned[dated.end("due"):]
    amount = _read_number(unplanned, EXPENSE)
    if amount is None and re.search(rf"\b(?:{EXPENSE})\b", unplanned):
        without_reserve = re.sub(rf"\b(?:{RESERVE})\s*[:=]?\s*{NUMBER}(?:\s*(?:{MONEY_UNIT})\b)?", " ", unplanned)
        without_dates = re.sub(rf"(?<![\d.]){DATE}(?![\d.])(?!\s*(?:{MONEY_UNIT})\b)", " ", without_reserve)
        money_hits = re.findall(EXPLICIT_MONEY, without_dates)
        if len(money_hits) == 1:
            amount = _money(money_hits[0])
        elif len(money_hits) > 1:
            raise ValueError("Укажите одну сумму для каждой роли.")
        else:
            cleaned = re.sub(r"\b(?:№|номер|договор\w*|сч[её]т\w*|сообщени\w*|ход\w*)\s*\d+\b", " ", without_dates)
            bare_hits = [
                hit for hit in re.findall(rf"(?<!\d)({NUMBER})(?!\d)", cleaned)
                if not re.fullmatch(r"\d{9}", hit)
            ]
            if len(bare_hits) == 1:
                amount = _money(bare_hits[0])
    if amount is None and (re.search(rf"\b(?:{EXPENSE})\b", unplanned)
                           or re.search(rf"{DATE}\s*(?:{PLAN_EXPENSE}|{PLAN_RECEIPT})\b", unplanned)):
        raise ForecastInputError("Укажите сумму расхода или поступления цифрами.")
    return amount


def _dated_forecast_expense(unplanned):
    return re.search(rf"\b(?:{EXPENSE})\s*[:=]?\s*(?:ещ[её]\s+)?{NUMBER}(?:\s+(?:{MONEY_UNIT})\b)?"
                     rf"\s+(?:(?:на|к)\s+)?(?P<due>{DATE}){DATE_END}", unplanned)


def _forecast_payment_day(query, today):
    unplanned = re.sub(PLAN_EVENT, "", _forecast_details(query))
    if dated := _dated_forecast_expense(unplanned):
        return _date(dated["due"], today)
    if dated := re.search(rf"({DATE}){DATE_END}\s+(?:{EXPENSE})\b", unplanned):
        return _date(dated[1], today)
    if re.search(r"\bпослезавтра\b", unplanned):
        return today + timedelta(days=2)
    if re.search(r"\bзавтра\b", unplanned):
        return today + timedelta(days=1)
    if not _has_recurrence(query) and re.search(
        r"\b(?:позже|через|в понедельник|во вторник|в среду|в четверг|в пятницу|"
        r"в субботу|в воскресенье|будущ\w*|следующ\w*)\b", unplanned,
    ):
        raise ForecastInputError("Укажите точную дату предполагаемого расхода.")
    return today


def _projection(today, balance, amount, reserve, events, *, payment_day=None):
    trajectory = [{"date": today.isoformat(), "kind": "opening", "amount_cents": balance,
                   "balance_cents": balance, "source": "bank_balance"}]
    if amount:
        payment = {"date": (payment_day or today).isoformat(), "kind": "new_payment",
                   "amount_cents": amount, "source": "user"}
        events = [payment, *events]
    for event in sorted(events, key=lambda event: (event["date"], event["kind"] == "receipt")):
        cents = event["amount_cents"]
        balance += cents if event["kind"] == "receipt" else -cents
        trajectory.append({**event, "balance_cents": balance})
    minimum = min(row["balance_cents"] for row in trajectory)
    return {
        "trajectory": trajectory, "horizon_balance_cents": balance, "minimum_balance_cents": minimum,
        "first_zero_shortfall_date": next((row["date"] for row in trajectory if row["balance_cents"] < 0), None),
        "first_reserve_shortfall_date": next((row["date"] for row in trajectory if row["balance_cents"] < reserve), None),
        "zero_shortfall_cents": max(0, -minimum),
        "reserve_shortfall_cents": max(0, reserve - minimum),
    }


def _pending_reservations(conn, client_id, account, page_size, facts, today):
    reservations = {}
    try:
        for offset in range(0, 1000000, page_size):
            page = _bank_call(
                facts, "documents", conn, client_id,
                doc_type="PAYDOCBY", status_id=17020, limit=page_size, offset=offset,
            )
            for item in page:
                if item.get("status", {}).get("id") != 17020:
                    continue
                details = _decode(item, today)
                if details["payer_account"] == account:
                    reservations[str(item["id"])] = details
            if len(page) < page_size:
                break
    except bank.BankError as error:
        facts.append({"event": "bank.result", "operation": "documents", "http_status": error.status, "code": error.code})
        return None
    return reservations


def _recurring_key(item):
    return (*_recipient_key(item), _normalize(item["purpose"] or ""), item["amount_cents"])


def _monthly_estimates(history, account, today, end):
    if end is None:
        return []
    series = {}
    for item in history:
        if (item["payer_account"] != account or item["currency_code"] != "933" or item["payment_type"] != "1"
                or not item["execution_date"] or item["execution_date"] > today or (item["amount_cents"] or 0) <= 0):
            continue
        key = _recurring_key(item)
        if all(key):
            series.setdefault(key, []).append(item)

    estimates = []
    for key, items in series.items():
        months = {}
        for item in items:
            day = item["execution_date"]
            months.setdefault(day.year * 12 + day.month - 1, []).append(item)
        last = max(months)
        window = [months.get(month, []) for month in range(last - 2, last + 1)]
        if any(len(entries) != 1 for entries in window):
            continue
        samples = [entries[0] for entries in window]
        days = sorted(item["execution_date"].day for item in samples)
        if days[-1] - days[0] > 3:
            continue
        year, month = divmod(last + 1, 12)
        month += 1
        if year > end.year:
            continue
        due = date(year, month, min(days[1], calendar.monthrange(year, month)[1]))
        if today <= due <= end:
            estimates.append((due, key, samples))
    return estimates


def _recurring_estimates(candidates, represented, reservations):
    reserved_keys = {_recurring_key(item) for item in reservations.values()}
    estimates = []
    for due, key, samples in candidates:
        latest = samples[-1]
        if key in reserved_keys or any(
            event["amount_cents"] == latest["amount_cents"]
            and abs((date.fromisoformat(event["date"]) - due).days) <= 3
            for event in represented
        ):
            continue
        estimates.append({
            "date": due.isoformat(), "amount_cents": latest["amount_cents"],
            "kind": "expense", "source": "estimated_recurring", "recipient_name": latest["name"],
            "source_documents": [
                {"document_id": item["document_id"], "execution_date": item["execution_date"].isoformat()}
                for item in samples
            ],
        })
    return sorted(estimates, key=lambda event: (event["date"], str(event["source_documents"][-1]["document_id"])))


def _action_amount(action):
    amount = action.get("amount_cents")
    if type(amount) is not int or not 0 < amount <= MAX_MONEY_CENTS:
        raise ValueError("Укажите положительную сумму в BYN с точностью до двух знаков.")
    return amount


def _action_date(action):
    value = action.get("date") or ""
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValueError("Укажите дату в формате ГГГГ-ММ-ДД.") from None


def _edit_plan(events, previous_plan, action, today, facts):
    event_id = action.get("event_id")
    shown = next((event for event in previous_plan if event["id"] == event_id), None)
    for index, event in enumerate(events):
        if (event.get("id") != event_id or event.get("source") != "user"
                or date.fromisoformat(event["date"]) < today):
            continue
        if event != shown:
            raise ValueError("Строка изменилась после показа прогноза. Проверьте обновлённый план.")
        if action["operation"] == "remove":
            del events[index]
            facts.append({"event": "forecast.plan_removed", "plan_event": event})
            return "Строка удалена. "
        due, amount = _action_date(action), _action_amount(action)
        if due < today:
            raise ValueError("Укажите текущую или будущую дату обязательства.")
        changed = {**event, "date": due.isoformat(), "amount_cents": amount}
        events[index] = changed
        facts.append({"event": "forecast.plan_updated", "previous": event, "plan_event": changed})
        return "Строка обновлена. "
    raise ValueError("Строка больше недоступна для изменения. Проверьте обновлённый план.")


def _forecast_recipients(conn, client_id, result):
    try:
        records = _bank_call(result["facts"], "counterparties", conn, client_id)
    except bank.BankError as error:
        result["facts"].append({"event": "bank.result", "operation": "counterparties",
                                "http_status": error.status, "code": error.code})
        records = []
    records = {str(item["counterparty_id"]): item for item in records}
    result["data"]["forecast_recipients"] = [
        {"id": key, "label": f"{item['name']} · {_mask(item['account'])}"} for key, item in records.items()
    ]
    result["context"]["forecast_snapshot"]["recipient_details"] = {
        key: [*_recipient_key(item), item["name"], item.get("bank")] for key, item in records.items()
    }
    return records


def _prepare_from_forecast(conn, client_id, profile, recipients, result, previous, action, today):
    current = result["context"]["forecast_snapshot"]
    balance, reserve, ceiling = (current[key] for key in ("balance_cents", "reserve_cents", "max_payment_cents"))
    changed = [label for key, label in (
        ("today", "текущая дата"), ("balance_cents", "доступный остаток"),
        ("plan", "строки плана"), ("max_payment_cents", "предел платежа"),
    ) if previous[key] != current[key]]
    note = f"Изменились данные прогноза ({', '.join(changed)}). " if changed else ""
    if "предел платежа" in changed:
        old_ceiling = previous["max_payment_cents"]
        before = f"{_format_money(old_ceiling)} BYN" if old_ceiling is not None else "неизвестен"
        after = f"{_format_money(ceiling)} BYN" if ceiling is not None else "неизвестен"
        note += f"Прежний предел — {before}, сейчас — {after}. "
    try:
        amount = _action_amount(action)
        if action.get("date") is not None:
            raise ValueError("Карточка готовится на сегодня. Для будущей даты используйте сравнение.")
        purpose = (action.get("purpose") or "").strip()
        if not purpose:
            raise ValueError("Укажите назначение платежа.")
        key = action.get("recipient_id")
        if key not in recipients or key not in previous["recipient_details"]:
            raise ValueError("Выберите получателя из обновлённого справочника.")
        if previous["recipient_details"][key] != current["recipient_details"][key]:
            raise ValueError("Реквизиты получателя изменились. Проверьте обновлённый справочник и выберите получателя снова.")
        if ceiling is None:
            raise ValueError("Предел на период неизвестен. Для перехода к черновику уточните план или получите прогноз на сегодня.")
        if amount > ceiling:
            raise ValueError(f"Сумма превышает рассчитанный предел {_format_money(ceiling)} BYN. Уменьшите сумму или сравните даты.")
        if balance - amount < reserve:
            raise ValueError("Доступного остатка не хватит на платёж с указанным резервом. Уменьшите сумму.")
        draft = _payment_snapshot(profile, recipients[key], result["forecast_account"], amount, reserve, purpose)
        validate_payment_fields(draft)
    except (ValueError, bank.BankError) as error:
        result["message"] = f"{note}{error}"
        return result

    result["facts"].append({
        "event": "forecast.prepare", "date": today.isoformat(), "amount_cents": amount,
        "previous_balance_cents": previous["balance_cents"], "balance_cents": balance,
        "previous_max_payment_cents": previous["max_payment_cents"], "max_payment_cents": ceiling,
        "plan_changed": previous["plan"] != current["plan"],
    })
    preview = _payment_preview(conn, client_id, draft, balance, result["facts"])
    preview["message"] = note + preview["message"]
    preview["data"]["max_payment_cents"] = ceiling
    return preview


def _has_recurrence(text):
    q = text.casefold()
    every_days = re.search(r"\b(?:кажд\w+|раз\s+в)\s+(\d+)\s*дн\w*\b", q)
    if every_days:
        return {"frequency": "every_n_days", "interval": max(1, int(every_days[1])), "label": f"раз в {every_days[1]} дн."}
    every_weeks = re.search(r"\b(?:кажд\w+|раз\s+в)\s+(\d+|дв[еу]\w*)\s*недел\w*\b", q)
    if every_weeks:
        raw_n = every_weeks[1]
        weeks = 2 if raw_n.startswith("дв") else max(1, int(raw_n))
        return {
            "frequency": "biweekly" if weeks == 2 else "every_n_days",
            "interval": 14 if weeks == 2 else weeks * 7,
            "label": "раз в 2 недели" if weeks == 2 else f"раз в {weeks} нед.",
        }
    every_months = re.search(r"\b(?:кажд\w+|раз\s+в)\s+(\d+)\s*месяц\w*\b", q)
    if every_months:
        months = max(1, int(every_months[1]))
        return {"frequency": "monthly", "interval": months, "label": f"раз в {months} мес."}
    weekday_hit = re.search(rf"\b(?:кажд\w+|по)\s+({WEEKDAY_PATTERN})\b", q)
    if weekday_hit:
        day_word = weekday_hit[1]
        weekday = next((num for stem, num in WEEKDAY_MAP.items() if day_word.startswith(stem)), None)
        if weekday is not None:
            return {"frequency": "weekly", "interval": 1, "weekday": weekday, "label": "еженедельно"}
    if re.search(r"\b(?:каждую\s+неделю|раз\s+в\s+неделю|еженедельн\w*)\b", q):
        return {"frequency": "weekly", "interval": 1, "label": "еженедельно"}
    if re.search(r"\b(?:каждый\s+месяц|раз\s+в\s+месяц|ежемесячн\w*)\b", q):
        return {"frequency": "monthly", "interval": 1, "label": "ежемесячно"}
    if re.search(r"\b(?:каждый\s+день|ежедневн\w*)\b", q):
        return {"frequency": "daily", "interval": 1, "label": "ежедневно"}
    return None


def _default_series_end(start_day, frequency):
    if frequency == "monthly":
        return _add_months(start_day, 3)
    month_end = date(start_day.year, start_day.month, calendar.monthrange(start_day.year, start_day.month)[1])
    if (month_end - start_day).days >= 7:
        return month_end
    return start_day + timedelta(days=28)


def _expand_recurring_events(
    start_day,
    end_day,
    *,
    amount_cents,
    kind="expense",
    frequency="once",
    interval_days=None,
    interval_months=1,
    weekday=None,
    occurrences=None,
    label=None,
    series_id=None,
):
    if amount_cents <= 0:
        raise ValueError("Укажите положительную сумму для события плана.")
    if frequency == "once":
        dates = [start_day]
    else:
        cursor = start_day
        if frequency == "weekly" and weekday is not None:
            offset = (weekday - cursor.weekday()) % 7
            cursor = cursor + timedelta(days=offset)
        effective_end = end_day or _default_series_end(cursor, frequency)
        if effective_end < cursor:
            raise ValueError("Дата окончания повторения должна быть не раньше даты начала.")
        limit = min(MAX_PLAN_SERIES_ITEMS, occurrences or MAX_PLAN_SERIES_ITEMS)
        dates = []
        idx = 0
        while len(dates) < limit:
            if frequency == "monthly":
                due = _add_months(cursor, idx * max(1, interval_months))
            elif frequency == "biweekly":
                due = cursor + timedelta(days=14 * idx)
            elif frequency == "daily":
                due = cursor + timedelta(days=idx)
            elif frequency == "every_n_days":
                due = cursor + timedelta(days=max(1, interval_days or 1) * idx)
            else:
                due = cursor + timedelta(days=7 * idx)
            if end_day is not None and due > end_day:
                break
            if end_day is None and occurrences is None and due > effective_end:
                break
            dates.append(due)
            idx += 1
    sid = series_id or (str(uuid4()) if len(dates) > 1 or frequency != "once" else None)
    rec_meta = (
        {"frequency": frequency, "interval": interval_days or interval_months or 1, "series_id": sid}
        if frequency != "once" else None
    )
    items = []
    for due in dates:
        entry = {
            "id": str(uuid4()),
            "date": due.isoformat(),
            "amount_cents": amount_cents,
            "source": "user",
            "kind": kind,
        }
        if label:
            entry["label"] = label
        if rec_meta:
            entry["recurrence"] = rec_meta
        items.append(entry)
    return items


def _resolve_forecast_draft_ref(query, active_draft, context):
    ctx = context or {}
    q = query.casefold()
    explicit_ref = bool(re.search(
        r"\b(?:этого|текущего|открытого)\s+(?:платеж\w*|перевод\w*|черновик\w*|расход\w*)"
        r"|(?:этой|текущей|открытой)\s+карточк\w*"
        r"|\bс\s+уч[её]том\s+(?:него|не[её]|карточк\w*)\b",
        q,
    ))
    if not explicit_ref:
        return None
    if active_draft and isinstance(active_draft.get("payment"), dict):
        payment = active_draft["payment"]
        amt = payment.get("amount_cents")
        if isinstance(amt, int) and amt > 0:
            return {
                "amount_cents": amt,
                "label": payment.get("recipient_name") or payment.get("purpose") or "Открытая карточка",
                "account": payment.get("account"),
            }
    if isinstance(ctx.get("seeded_forecast_amount"), int) and ctx["seeded_forecast_amount"] > 0:
        return {
            "amount_cents": ctx["seeded_forecast_amount"],
            "label": ctx.get("seeded_forecast_label") or "Платёж из контекста",
            "account": ctx.get("selected_account"),
        }
    return None


def _parse_plan_entries(query, today, end_day, *, plan_start=None, draft_ref=None):
    details = _forecast_details(query)
    parsed = []
    consumed_spans = []
    for match in re.finditer(PLAN_EVENT, details):
        due = _date(match[1], today)
        cents = _money(match[3])
        if cents <= 0 or due < today:
            raise ValueError("Укажите положительную сумму и дату планового события.")
        kind = "receipt" if re.fullmatch(PLAN_RECEIPT, match["kind"]) else "expense"
        parsed.append({"date": due.isoformat(), "amount_cents": cents, "kind": kind})
        consumed_spans.append(match.span())

    rev_pattern = rf"\b(?P<kind>{PLAN_EXPENSE}|{PLAN_RECEIPT})\s*[:=]?\s*(?P<amt>{NUMBER})(?:\s*(?P<unit>{MONEY_UNIT}))?\s+(?:на|к|от|за)?\s*(?P<day>{DATE}){DATE_END}"
    for match in re.finditer(rev_pattern, details):
        if any(not (match.end() <= s or match.start() >= e) for s, e in consumed_spans):
            continue
        prefix = details[max(0, match.start() - 32):match.start()]
        if re.search(rf"\b(?:{REPEAT})\b", prefix):
            continue
        if re.fullmatch(r"\d{9}", match["amt"].strip()) and not match["unit"]:
            continue
        due = _date(match["day"], today)
        cents = _money(match["amt"])
        if cents <= 0 or due < today:
            raise ValueError("Укажите положительную сумму и дату планового события.")
        kind = "receipt" if re.fullmatch(PLAN_RECEIPT, match["kind"]) else "expense"
        parsed.append({"date": due.isoformat(), "amount_cents": cents, "kind": kind})
        consumed_spans.append(match.span())

    remaining = details
    for start_idx, end_idx in sorted(consumed_spans, reverse=True):
        remaining = remaining[:start_idx] + " " + remaining[end_idx:]

    recurring_notes = []
    recurring_used_draft = False
    effective_end = end_day
    clauses = [part.strip() for part in re.split(r"[;\n]+|,\s*", remaining) if part.strip()]
    for clause in clauses:
        rec = _has_recurrence(clause)
        if not rec:
            continue
        clause_start = plan_start or today
        interval_val = rec["interval"]
        if rec["frequency"] == "weekly" and rec.get("weekday") is not None:
            offset = (rec["weekday"] - clause_start.weekday()) % 7
            clause_start = clause_start + timedelta(days=offset)
        clause_kind = "receipt" if re.search(rf"\b(?:{PLAN_RECEIPT})\b", clause) else "expense"
        cleaned_clause = _strip_recurrence_numbers(clause)
        cleaned_clause = re.sub(rf"(?<![\d.]){DATE}(?![\d.])(?!\s*(?:{MONEY_UNIT})\b)", " ", cleaned_clause)
        cleaned_clause = re.sub(rf"\b(?:{RESERVE})\s*[:=]?\s*{NUMBER}(?:\s*(?:{MONEY_UNIT})\b)?", " ", cleaned_clause)
        money_hits = re.findall(EXPLICIT_MONEY, cleaned_clause)
        if not money_hits:
            money_hits = re.findall(rf"\b(?:{EXPENSE}|{PLAN_EXPENSE}|{PLAN_RECEIPT})\s*[:=]?\s*({NUMBER})", cleaned_clause)
        if not money_hits:
            cleaned_bare = re.sub(r"\b(?:№|номер|договор\w*|сч[её]т\w*)\s*\d+\b", " ", cleaned_clause)
            money_hits = [
                h for h in re.findall(rf"(?<!\d)({NUMBER})(?!\d)", cleaned_bare)
                if not re.fullmatch(r"\d{9}", h)
            ]
        series_amount = None
        series_label = None
        if money_hits:
            series_amount = _money(money_hits[-1])
        elif draft_ref is not None:
            series_amount = draft_ref["amount_cents"]
            series_label = draft_ref["label"]
            recurring_used_draft = True
        if series_amount is None:
            continue
        if series_amount <= 0:
            raise ValueError("Укажите положительную сумму для повторяющегося события плана.")
        label_match = re.search(r"\b(?:за|по)\s+([a-zа-яё0-9«»\"'\- ]{2,40})", cleaned_clause)
        if not series_label and label_match:
            candidate_label = label_match[1].strip(" .,:;")
            if not re.search(rf"\b(?:{MONEY_UNIT}|недел\w*|месяц\w*|год\w*)\b", candidate_label):
                series_label = candidate_label
        display_label = f"{series_label} · {rec['label']}" if series_label else rec["label"].capitalize()
        if effective_end is None:
            effective_end = _default_series_end(clause_start, rec["frequency"])
        series_events = _expand_recurring_events(
            clause_start,
            effective_end,
            amount_cents=series_amount,
            kind=clause_kind,
            frequency=rec["frequency"],
            interval_days=interval_val if rec["frequency"] in {"every_n_days", "biweekly"} else None,
            interval_months=interval_val if rec["frequency"] == "monthly" else 1,
            weekday=rec.get("weekday"),
            label=display_label,
        )
        parsed.extend(series_events)
        recurring_notes.append(
            f"{display_label} ({len(series_events)}× по {_format_money(series_amount)} BYN)"
        )
    if effective_end is None and parsed:
        effective_end = max(date.fromisoformat(entry["date"]) for entry in parsed)
    return parsed, effective_end, recurring_notes, recurring_used_draft


def _add_plan_events(events, action, today, facts):
    due = _action_date(action)
    if due < today:
        raise ValueError("Укажите текущую или будущую дату начала события.")
    amount = _action_amount(action)
    kind = action.get("kind") or "expense"
    if kind not in {"expense", "receipt"}:
        raise ValueError("Укажите тип события: расход или поступление.")
    frequency = action.get("frequency") or "once"
    end_raw = action.get("end_date")
    end_day = date.fromisoformat(end_raw) if isinstance(end_raw, str) and end_raw else None
    interval_days = action.get("interval_days")
    occurrences = action.get("occurrences")
    raw_label = action.get("label")
    label = raw_label.strip() if isinstance(raw_label, str) and raw_label.strip() else None
    generated = _expand_recurring_events(
        due,
        end_day,
        amount_cents=amount,
        kind=kind,
        frequency=frequency,
        interval_days=interval_days,
        occurrences=occurrences,
        label=label,
    )
    added = []
    for item in generated:
        if not any(
            existing.get("date") == item["date"]
            and existing.get("amount_cents") == item["amount_cents"]
            and existing.get("kind", "expense") == item["kind"]
            and existing.get("label") == item.get("label")
            for existing in events
        ):
            events.append(item)
            added.append(item)
    facts.append({
        "event": "forecast.plan_added",
        "added_count": len(added),
        "frequency": frequency,
        "kind": kind,
        "label": label,
    })
    max_date = max((date.fromisoformat(item["date"]) for item in generated), default=due)
    notice = (
        f"Добавлено событий в план: {len(added)}. "
        if added else "Такие события уже есть в плане. "
    )
    return notice, max_date


def _clear_plan_events(events, action, today, facts):
    series_id = action.get("series_id") if isinstance(action, dict) else None
    before = len(events)
    if series_id:
        kept = [
            ev for ev in events
            if not (ev.get("source") == "user" and (ev.get("recurrence") or {}).get("series_id") == series_id)
        ]
    else:
        kept = [
            ev for ev in events
            if not (ev.get("source") == "user" and date.fromisoformat(ev["date"]) >= today)
        ]
    removed_count = before - len(kept)
    events[:] = kept
    facts.append({"event": "forecast.plan_cleared", "removed_count": removed_count})
    return f"План очищен (удалено событий: {removed_count}). " if removed_count else "В плане не было событий для удаления. "


def _period_breakdown(today, end, balance, amount, reserve, expenses, receipts, *, payment_day=None):
    if end is None or end <= today:
        return []
    total_days = (end - today).days + 1
    if total_days < 6:
        return []
    buckets = []
    use_monthly = total_days > 45
    cursor = today
    while cursor <= end:
        if use_monthly:
            month_last = date(cursor.year, cursor.month, calendar.monthrange(cursor.year, cursor.month)[1])
            bucket_end = min(end, month_last)
            label = f"{cursor:%m.%Y}"
        else:
            bucket_end = min(end, cursor + timedelta(days=6))
            label = f"{cursor:%d.%m}–{bucket_end:%d.%m}"
        buckets.append({"start": cursor, "end": bucket_end, "label": label})
        cursor = bucket_end + timedelta(days=1)

    pay_date = (payment_day or today).isoformat()
    running = balance
    rows = []
    for bucket in buckets:
        opening = running
        b_start = bucket["start"].isoformat()
        b_end = bucket["end"].isoformat()
        exp_sum = 0
        rec_sum = 0
        count = 0
        if amount and b_start <= pay_date <= b_end:
            exp_sum += amount
            count += 1
        for ev in expenses:
            if b_start <= ev["date"] <= b_end:
                exp_sum += ev["amount_cents"]
                count += 1
        for ev in receipts:
            if b_start <= ev["date"] <= b_end:
                rec_sum += ev["amount_cents"]
                count += 1
        closing = opening - exp_sum
        running = closing
        row = {
            "label": bucket["label"],
            "start_date": b_start,
            "end_date": b_end,
            "opening_balance_cents": opening,
            "expenses_cents": exp_sum,
            "receipts_cents": rec_sum,
            "closing_balance_cents": closing,
            "events_count": count,
        }
        rows.append(row)
    return rows


def _forecast(query, today, end, amount, reserve, balance, history, forecast_events, facts, account,
              context, conn, client_id, page_size, forecast_action=None, *, payment_day, history_available,
              plan_start=None, draft_ref=None):
    if end is not None and end < today:
        raise ValueError("Горизонт прогноза должен включать текущую дату или более поздние дни.")
    events = [
        {**event, "id": event.get("id") or str(uuid4()), "kind": event.get("kind", "expense")}
        if event.get("source") == "user" else event
        for event in (forecast_events or [])
    ]
    period = _forecast_details(query)
    operation = forecast_action["operation"] if forecast_action else None
    notice = ""
    recurring_notes = []
    if operation in {"update", "remove"}:
        try:
            notice = _edit_plan(events, context["forecast_snapshot"]["plan"], forecast_action, today, facts)
        except ValueError as error:
            notice = f"{error} "
    elif operation == "add":
        try:
            notice, max_added = _add_plan_events(events, forecast_action, today, facts)
            if max_added > (end or today):
                end = max_added
        except ValueError as error:
            notice = f"{error} "
    elif operation == "clear_plan":
        notice = _clear_plan_events(events, forecast_action, today, facts)

    if not forecast_action and not context.get("forecast_snapshot"):
        if re.search(r"\b(?:очист\w*|сброс\w*|удал\w*)\s+(?:весь\s+|все\s+(?:события\s+)?)?план\b", query.casefold()):
            notice += _clear_plan_events(events, {}, today, facts)
        parsed_entries, parsed_end, recurring_notes, recurring_used_draft = _parse_plan_entries(
            query, today, end, plan_start=plan_start, draft_ref=draft_ref,
        )
        if parsed_end is not None and (end is None or parsed_end > end):
            end = parsed_end
        for entry in parsed_entries:
            day = entry["date"]
            cents = entry["amount_cents"]
            kind = entry.get("kind", "expense")
            label = entry.get("label")
            if not any(
                item["date"] == day and item["amount_cents"] == cents
                and item.get("kind", "expense") == kind and item.get("label") == label
                for item in events
            ):
                new_event = {"id": str(uuid4()), "date": day, "amount_cents": cents, "source": "user", "kind": kind}
                if label:
                    new_event["label"] = label
                if entry.get("recurrence"):
                    new_event["recurrence"] = entry["recurrence"]
                events.append(new_event)
        if recurring_notes:
            facts.append({"event": "forecast.plan_added", "added_count": len(parsed_entries), "series": recurring_notes})
            if recurring_used_draft and draft_ref and amount == draft_ref["amount_cents"]:
                amount = None

    assumed = []
    repeat = re.search(rf"\b(?:{REPEAT})\b.*?({DATE})", period)
    if repeat and history_available:
        requested = _date(repeat[1], today)
        matches = [
            item for item in history if _matches(period, item) and (item["amount_cents"] or 0) > 0
            and item["payer_account"] == account and item["currency_code"] == "933"
        ]
        if not matches or not today <= requested:
            return _result(
                "clarification", "Укажите получателя и дату предполагаемого повтора из истории.",
                facts=[*facts, {"event": "forecast.repeat_missing"}], context=context,
            )
        source = matches[0]
        if requested <= (end or today):
            assumed.append({
                "date": requested.isoformat(), "amount_cents": source["amount_cents"], "kind": "expense",
                "source": "assumed_repeat", "document_id": source["document_id"],
            })

    executed_ids = {str(item["document_id"]) for item in history if item["payer_account"] == account}
    upcoming = [
        {**event, "kind": event.get("kind", "expense")} for event in events
        if date.fromisoformat(event["date"]) >= today
    ]
    active = [
        event for event in upcoming
        if date.fromisoformat(event["date"]) <= (end or today)
        and not event.get("included_in_available") and event.get("status") != "executed"
        and str(event.get("document_id")) not in executed_ids
        and (history_available or event.get("source") == "user" and not event.get("document_id"))
    ]
    expenses = [event for event in active if event["kind"] == "expense"]
    receipts = [event for event in active if event["kind"] == "receipt"]
    recurring_choice = context.get("selected_recurring")
    candidates = _monthly_estimates(history, account, today, end) if recurring_choice != "skip" else []
    reservations = None
    if history_available:
        reservations = _pending_reservations(conn, client_id, account, page_size, facts, today) if expenses or candidates else {}
    if reservations:
        expenses = [event for event in expenses if str(event.get("document_id")) not in reservations]
    if assumed and any(
        (event["date"], event["amount_cents"]) == (assumed[0]["date"], assumed[0]["amount_cents"])
        for event in expenses
    ):
        repeat_role = context.get("selected_repeat_role")
        if repeat_role is None:
            return _choice_result(
                "repeat_role",
                [
                    {"id": "same", "value": "same", "label": "Уже в календаре"},
                    {"id": "additional", "value": "additional", "label": "Отдельный расход"},
                ],
                {**context, "selected_account": account},
                "Предполагаемый повтор совпадает по дате и сумме с планом. Это то же обязательство или отдельный расход?",
                [*facts, {"event": "forecast.repeat_role_needed", "amount_cents": assumed[0]["amount_cents"],
                          "date": assumed[0]["date"], "document_id": assumed[0]["document_id"]}],
            )
        if repeat_role == "same":
            assumed.clear()
    hold_link_unknown = bool(expenses) and (
        reservations is None
        or any(event.get("hold_link_unknown") or reservations and not event.get("document_id") for event in expenses)
    )
    role = context.get("selected_forecast_amount_role")
    if amount and role is None and not context.get("forecast_snapshot") and any(
        event["kind"] == "expense" and event["amount_cents"] == amount for event in upcoming + assumed
    ):
        return _choice_result(
            "forecast_amount_role",
            [
                {"id": "new", "value": "new", "label": "Новый расход сегодня"},
                {"id": "scheduled", "value": "scheduled", "label": "Уже в календаре"},
            ],
            {**context, "selected_account": account},
            "Сумма совпадает с плановым расходом. Это новый платёж или уже учтённое обязательство?",
            [*facts, {"event": "forecast.amount_role_needed", "amount_cents": amount}],
        )
    if role == "scheduled":
        amount = None
    represented = [event for event in upcoming if event["kind"] == "expense"] + assumed
    if amount:
        represented.append({"date": payment_day.isoformat(), "amount_cents": amount})
    estimates = _recurring_estimates(candidates, represented, reservations) if reservations is not None else []
    recurring_included = (
        estimates if recurring_choice == "include" and estimates == context.get("recurring_estimates") else []
    )
    base = _projection(today, balance, amount, reserve, expenses, payment_day=payment_day)
    after = next((row["balance_cents"] for row in base["trajectory"] if row["kind"] == "new_payment"), balance)
    baseline_minimum = _projection(today, balance, None, reserve, expenses)["minimum_balance_cents"]
    calendar_status = "unavailable"
    if expenses or receipts:
        calendar_status = "available"
    elif forecast_events is not None or events:
        calendar_status = "empty"
    max_payment = None
    if history_available and (balance <= reserve or not hold_link_unknown and (expenses or end in {None, today})):
        max_payment = max(0, baseline_minimum - reserve)
    conditional_events = assumed + receipts + recurring_included
    conditional = (
        _projection(today, balance, amount, reserve, expenses + conditional_events, payment_day=payment_day)
        if conditional_events else None
    )

    breakdown = _period_breakdown(
        today, end, balance, amount, reserve, expenses, receipts, payment_day=payment_day,
    )
    planned_receipts_cents = sum(event["amount_cents"] for event in receipts)
    known_expenses_cents = sum(event["amount_cents"] for event in expenses)
    result = {
        "balance_cents": balance, "amount_cents": amount or 0, "reserve_cents": reserve,
        "after_cents": after, "known_expenses_cents": known_expenses_cents,
        "planned_receipts_cents": planned_receipts_cents,
        "net_planned_cents": planned_receipts_cents - known_expenses_cents - (amount or 0),
        "horizon": end.isoformat() if end else None, "events": expenses, "currency": "BYN",
        "payment_day": payment_day.isoformat() if amount else None,
        **base,
        "base_horizon_balance_cents": base["horizon_balance_cents"],
        "calendar_status": calendar_status,
        "max_payment_cents": max_payment, "baseline_minimum_cents": baseline_minimum,
        "baseline_zero_shortfall_cents": max(0, -baseline_minimum),
        "baseline_reserve_shortfall_cents": max(0, reserve - baseline_minimum),
        "hold_link_unknown": hold_link_unknown,
        "history_unavailable": not history_available,
        "conditional": conditional,
    }
    if breakdown:
        result["period_breakdown"] = breakdown
    if recurring_notes:
        notice = f"План обновлён: {'; '.join(recurring_notes)}. {notice}"
    message = (
        f"После предполагаемого расхода {payment_day:%d.%m.%Y} по учтённым событиям останется {_format_money(after)} BYN."
        if amount and payment_day != today else f"После предполагаемого расхода останется {_format_money(after)} BYN."
        if amount else f"Сейчас доступно {_format_money(balance)} BYN."
    )
    if end and expenses:
        message += f" К {end:%d.%m.%Y} по указанным списаниям останется {_format_money(base['horizon_balance_cents'])} BYN."
        message += " Остальные расходы неизвестны."
    elif end and calendar_status == "unavailable":
        message += " На запрошенный период нет известных плановых списаний. Укажите даты и суммы, чтобы посчитать остаток на этот период."
    elif end:
        message += " В предоставленном плане нет списаний на этот период. По остальным расходам данных нет."
    if base["first_reserve_shortfall_date"]:
        first = date.fromisoformat(base["first_reserve_shortfall_date"])
        message += f" Остаток впервые окажется ниже резерва {first:%d.%m.%Y}."
    if base["first_zero_shortfall_date"]:
        first = date.fromisoformat(base["first_zero_shortfall_date"])
        message += f" Остаток впервые станет отрицательным {first:%d.%m.%Y}."
    if max_payment is not None:
        message += f" Максимум платежа сегодня по известным данным — {_format_money(max_payment)} BYN."
    if baseline_minimum < reserve:
        message += f" Даже без нового платежа до резерва не хватит {_format_money(reserve - baseline_minimum)} BYN."
    if conditional:
        conditions = [label for present, label in (
            (receipts, "ожидаемые поступления"), (assumed, "предполагаемый повтор из истории"),
            (recurring_included, "оценку регулярных списаний"),
        ) if present]
        message += f" Если учесть {' и '.join(conditions)}, остаток составит {_format_money(conditional['horizon_balance_cents'])} BYN."
    if hold_link_unknown:
        message += " Связь между планом и банковскими резервированиями неизвестна. Некоторые суммы могли уже уменьшить доступный остаток."
    if not history_available:
        message += " История документов временно недоступна. Расчёт использует доступный остаток и заданный вами план. Повторите проверку позже, чтобы учесть историю и определить предел платежа."
    if estimates:
        result.update(recurring_estimates=estimates, recurring_status="included" if recurring_included else "proposed")
    if recurring_choice == "include" and not recurring_included:
        message += " Данные для оценки изменились. Прежнее допущение не учтено."
    plan_events = sorted(
        (event for event in upcoming if event.get("source") == "user"),
        key=lambda event: (event["date"], event["id"]),
    )
    result["plan_events"] = plan_events
    result["forecast_account"] = _mask(account)
    result["today"] = today.isoformat()
    context = {**context, "selected_account": account, "forecast_snapshot": {
        "amount_cents": amount or 0, "reserve_cents": reserve, "horizon": result["horizon"],
        "payment_day": result["payment_day"],
        "balance_cents": balance, "max_payment_cents": max_payment, "plan": plan_events, "today": result["today"],
    }}
    if operation == "compare":
        try:
            due, compared_amount = _action_date(forecast_action), _action_amount(forecast_action)
            if not end or not today < due <= end:
                raise ValueError("Выберите дату после сегодняшней в пределах горизонта прогноза.")
            result["comparison"] = {
                "date": due.isoformat(), "amount_cents": compared_amount,
                "today": _projection(today, balance, compared_amount, reserve, expenses),
                "later": _projection(today, balance, compared_amount, reserve, expenses, payment_day=due),
            }
            if conditional_events:
                effective = expenses + conditional_events
                result["comparison"].update(
                    conditional_today=_projection(today, balance, compared_amount, reserve, effective),
                    conditional_later=_projection(today, balance, compared_amount, reserve, effective, payment_day=due),
                )
            notice = "Сравнение двух дат рассчитано по одному плану. "
        except ValueError as error:
            notice = f"{error} "
    actions = []
    if estimates and not recurring_included:
        message += " В истории есть серии одинаковых ежемесячных списаний. Учесть ближайшие повторы как допущение?"
        proposal = _choice_result(
            "recurring",
            [
                {"id": "include_recurring", "value": "include", "label": "Учесть регулярные списания"},
                {"id": "skip_recurring", "value": "skip", "label": "Оставить расчёт без оценки"},
            ],
            {**context, "selected_account": account, "recurring_estimates": estimates},
            message, facts,
        )
        result.update(proposal["data"])
        actions = proposal["actions"]
        context = proposal["context"]
    return _result(
        "forecast", notice + message, data=result, actions=actions,
        facts=[*facts, {"event": "forecast.calculated", **result}],
        forecast_events=events if events or forecast_events is not None else None,
        forecast_account=account, context=context,
    )


def _cents_to_cmd(cents):
    return f"{Decimal(cents) / 100:.2f}"


def _short_turn_label(item):
    snap = item.get("snapshot") or {}
    parts = []
    if snap.get("recipient_name"):
        parts.append(snap["recipient_name"])
    if snap.get("amount_cents") is not None:
        parts.append(f"{_format_money(snap['amount_cents'])} BYN")
    elif snap.get("balance_cents") is not None:
        parts.append(f"остаток {_format_money(snap['balance_cents'])} BYN")
    if snap.get("horizon_balance_cents") is not None:
        parts.append(f"прогноз {_format_money(snap['horizon_balance_cents'])} BYN")
    return " · ".join(parts) if parts else _mask_llm_text(item.get("user_message") or "")[:60]


def _turn_matches_entity(query, item):
    snap = item.get("snapshot") or {}
    name = snap.get("recipient_name") or ""
    unp = snap.get("recipient_unp") or ""
    if (name or unp) and _matches(query, {"name": name, "unp": unp}):
        return True
    q = query.casefold()
    intent = item.get("intent") or ""
    if re.search(r"\b(?:прогноз|расч[её]т|хватит)\b", q) and intent == "forecast":
        return True
    if re.search(r"\b(?:плат[её]ж|перевод|повтор|черновик)\b", q) and intent in {"history", "saved_recipient", "find_transactions"}:
        return True
    if re.search(r"\b(?:поиск|найд|истори)\b", q) and intent == "find_transactions":
        return True
    if re.search(r"\b(?:свер|контрагент)\b", q) and intent == "check_recipient":
        return True
    if re.search(r"\b(?:остат|баланс)\b", q) and intent == "balance":
        return True
    return False


def _resolve_context_turns(message, history, *, mode="recall", candidate_turns=None):
    by_turn = {item["turn_number"]: item for item in history}
    query = message.strip().casefold()

    explicit_nums = [
        int(hit) for hit in re.findall(r"(?:\b(?:сообщени[еияю]|ход[еау]?)\s*(?:№|#)?\s*|(?:#|№)\s*)(\d+)\b", query)
        if int(hit) in by_turn
    ]
    if explicit_nums:
        seen = []
        for num in explicit_nums:
            if num not in seen:
                seen.append(num)
        return [by_turn[num] for num in seen]

    if candidate_turns:
        valid = []
        for num in candidate_turns:
            if isinstance(num, int) and num in by_turn and num not in valid:
                valid.append(num)
        if valid:
            return [by_turn[num] for num in valid]

    entity_hits = [item for item in history if _turn_matches_entity(query, item)]
    early_cue = bool(re.search(
        r"\b(?:в\s+начале|с\s+начала|из\s+начала|перв\w*|ранн\w*|изначальн\w*)\b", query,
    ))
    plural_cue = bool(re.search(r"\b(?:какие|все|первых\s+сообщени|обзор|список)\b", query))
    if mode == "recall" and plural_cue and early_cue and not entity_hits:
        return list(history[:min(3, len(history))])

    pool = entity_hits or [
        item for item in history
        if item.get("state") not in {"clarification", "no_trace", "bank_error", "context_recall"}
    ] or list(history)

    if re.search(r"\bвтор\w+\b", query) and len(pool) >= 2:
        return [pool[1]]
    if early_cue:
        return [pool[0]]
    return [pool[-1]]


def _ordinal_index_from_message(message, count):
    if count <= 0:
        return None
    query = message.strip().casefold()
    ordinals = (
        (r"\bперв\w+", 1), (r"\bвтор\w+", 2), (r"\bтрет\w+", 3), (r"\bчетв[её]рт\w+", 4),
        (r"\bпят\w+", 5), (r"\bшест\w+", 6), (r"\bседьм\w+", 7), (r"\bвосьм\w+", 8),
        (r"\bдевят\w+", 9), (r"\bдесят\w+", 10),
    )
    for pattern, idx in ordinals:
        if re.search(pattern, query) and idx <= count:
            return idx
    if re.search(r"\bпредпоследн\w+", query) and count >= 2:
        return count - 1
    if re.search(r"\bпоследн\w+\s+(?:из\s+(?:списка|них)|в\s+списке)\b", query):
        return count
    num_match = re.search(r"(?:№|#|\bстрок[аеу]?\s*|\bпункт\w*\s*)(\d+)\b", query)
    if num_match:
        idx = int(num_match[1])
        if 1 <= idx <= count:
            return idx
    return None


def _resolve_list_document_id(item, *, target_document_id=None, target_item_index=None, message=""):
    snap = item.get("snapshot") or {}
    items = snap.get("transactions") or snap.get("listed_documents") or []
    doc_ids = [entry.get("document_id") for entry in items if entry.get("document_id") is not None]
    if not doc_ids:
        doc_ids = [doc_id for doc_id in (snap.get("document_ids") or []) if isinstance(doc_id, int)]
    if not doc_ids:
        return target_document_id if isinstance(target_document_id, int) else snap.get("document_id")
    idx = target_item_index if isinstance(target_item_index, int) else _ordinal_index_from_message(message, len(doc_ids))
    if idx is not None and 1 <= idx <= len(doc_ids):
        return doc_ids[idx - 1]
    if isinstance(target_document_id, int) and target_document_id in doc_ids:
        return target_document_id
    return None


def _turn_has_list_or_docs(item):
    snap = item.get("snapshot") or {}
    return bool(snap.get("transactions") or snap.get("listed_documents") or snap.get("document_ids"))


def reason_over_context(url, message, history, *, intent_hint=None, active_draft=None,
                        model_name="qwen3:4b", model_key=None):
    """Build an extended multi-step reasoning plan over earlier chat turns via the local LLM or fallback."""
    ctx_size = _llm_ctx_size()
    context_memory_mb = _llm_context_memory_mb()
    mode_hint = (
        "modify"
        if intent_hint in {"context_modify", "forecast"}
        or (
            intent_hint != "context_recall"
            and bool(re.search(
                r"\b(?:измени|поменяй|замени|пересчитай|просчита\w*|рассчита\w*|посчита\w*|спланиру\w*|созда\w*|состав\w*|вернись|повтори|оплати|сделай|добавь|очист\w*|сброс\w*)\b",
                message.casefold(),
            ))
        )
        else "recall"
    )
    llm_plan = None
    llm_used = False
    if url and (history or active_draft):
        history_block = _format_llm_history(history, ctx_size=ctx_size) if history else "История сообщений пуста."
        draft_block = f"\n{format_active_draft_summary(active_draft)}\n" if active_draft else ""
        schema = {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["recall", "modify"]},
                "target_turns": {"type": "array", "items": {"type": "integer"}, "minItems": 1, "maxItems": 4},
                "operation": {
                    "type": "string",
                    "enum": ["history", "saved_recipient", "forecast", "find_transactions", "check_recipient", "balance", "recall"],
                },
                "reasoning_steps": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 4},
                "target_document_id": {"type": ["integer", "null"]},
                "target_item_index": {"type": ["integer", "null"]},
                "amount_byn": {"type": ["number", "null"]},
                "reserve_byn": {"type": ["number", "null"]},
                "purpose": {"type": ["string", "null"]},
                "recipient_query": {"type": ["string", "null"]},
                "horizon_date": {"type": ["string", "null"]},
                "answer": {"type": ["string", "null"]},
            },
            "required": ["mode", "target_turns", "operation", "reasoning_steps"],
            "additionalProperties": False,
        }
        request = {
            "model": model_name,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Ты анализируешь полный контекст диалога с начала чата и строишь цепочку рассуждений. "
                        "Верни только JSON по схеме. Выбери mode='recall', если пользователь спрашивает факты, пояснения или итоги из прошлых сообщений, "
                        "или mode='modify', если нужно вернуться к более раннему платежу, элементу списка, открытой карточке, поиску или прогнозу "
                        "и повторить, пересчитать или изменить его. "
                        "В target_turns укажи номера сообщений [1..N]. "
                        "Если пользователь выбирает элемент списка (например «четвёртый платёж из списка», «второй из них», «последний из списка»), "
                        "укажи его порядковый номер 1..N в target_item_index и точный ID в target_document_id, а в operation выбери 'history' (или 'forecast' для вопроса «сколько останется»). "
                        "Если пользователь просит другую сумму или расчёт (включая «на 200 больше», «половину», «10 рублей»), посчитай и укажи число в amount_byn. "
                        "Если задан резерв — reserve_byn, новое назначение — purpose, новый горизонт — horizon_date (YYYY-MM-DD). "
                        "Для mode='recall' напиши естественный, точный и краткий ответ на русском в поле answer, опираясь только на проверенные данные из истории. "
                        "В reasoning_steps напиши 2-3 коротких шага на русском без выдумывания сумм или счетов.\n\n"
                        f"{draft_block}"
                        f"История чата (окно {ctx_size} токенов):\n{history_block}"
                    ),
                },
                {"role": "user", "content": _mask_llm_text(message)},
            ],
            "stream": False,
            "temperature": 0,
            "max_tokens": min(512, _llm_max_tokens()),
            "response_format": {"type": "json_schema", "json_schema": {"name": "context_reasoning", "schema": schema}},
        }
        candidate = _call_local_llm(url, request, model_key=model_key, max_bytes=32768)
        if isinstance(candidate, dict) and isinstance(candidate.get("reasoning_steps"), list):
            llm_plan = candidate
            llm_used = True

    mode = llm_plan.get("mode") if llm_plan and llm_plan.get("mode") in {"recall", "modify"} else mode_hint
    if intent_hint in {"context_recall", "context_modify"}:
        mode = "recall" if intent_hint == "context_recall" else "modify"
    elif intent_hint in {"history", "saved_recipient", "forecast", "find_transactions"} and mode_hint == "modify":
        mode = "modify"
    resolved = _resolve_context_turns(
        message, history, mode=mode, candidate_turns=llm_plan.get("target_turns") if llm_plan else None,
    ) if history else []
    if resolved and _ordinal_index_from_message(message, 20) is not None and not _turn_has_list_or_docs(resolved[0]):
        list_turns = [item for item in history if _turn_has_list_or_docs(item)]
        if list_turns:
            resolved = [list_turns[-1]]
    steps = [
        str(step).strip()
        for step in (llm_plan.get("reasoning_steps") if llm_plan else [])
        if str(step).strip()
    ][:5]
    resolved_operation = llm_plan.get("operation") if llm_plan else None
    if intent_hint == "forecast" and mode == "modify":
        resolved_operation = "forecast"
    return {
        "mode": mode,
        "resolved": resolved,
        "operation": resolved_operation,
        "steps": steps,
        "llm_used": llm_used,
        "context_window_tokens": ctx_size,
        "context_memory_mb": context_memory_mb,
        "history_turns_count": len(history),
        "target_document_id": llm_plan.get("target_document_id") if llm_plan else None,
        "target_item_index": llm_plan.get("target_item_index") if llm_plan else None,
        "amount_byn": llm_plan.get("amount_byn") if llm_plan else None,
        "reserve_byn": llm_plan.get("reserve_byn") if llm_plan else None,
        "purpose": llm_plan.get("purpose") if llm_plan else None,
        "recipient_query": llm_plan.get("recipient_query") if llm_plan else None,
        "horizon_date": llm_plan.get("horizon_date") if llm_plan else None,
        "answer": llm_plan.get("answer") if llm_plan else None,
    }


def _describe_turn_facts(item):
    snap = item.get("snapshot") or {}
    parts = [f"Сообщение №{item['turn_number']}"]
    if snap.get("recipient_name"):
        rec = snap["recipient_name"]
        if snap.get("recipient_unp"):
            rec += f" (УНП {snap['recipient_unp']})"
        parts.append(f"получатель: {rec}")
    if snap.get("document_id"):
        parts.append(f"документ № {snap['document_id']}")
    if snap.get("execution_date"):
        parts.append(f"дата исполнения: {snap['execution_date']}")
    if snap.get("amount_cents") is not None:
        parts.append(f"сумма: {_format_money(snap['amount_cents'])} BYN")
    if snap.get("reserve_cents"):
        parts.append(f"резерв: {_format_money(snap['reserve_cents'])} BYN")
    if snap.get("purpose"):
        parts.append(f"назначение: «{snap['purpose']}»")
    if snap.get("account_mask"):
        parts.append(f"счёт списания: {snap['account_mask']}")
    if snap.get("balance_cents") is not None:
        parts.append(f"остаток на момент расчёта: {_format_money(snap['balance_cents'])} BYN")
    if snap.get("horizon"):
        parts.append(f"горизонт прогноза: {snap['horizon']}")
    if snap.get("horizon_balance_cents") is not None:
        parts.append(f"остаток к горизонту: {_format_money(snap['horizon_balance_cents'])} BYN")
    if snap.get("max_payment_cents") is not None:
        parts.append(f"предел платежа сегодня: {_format_money(snap['max_payment_cents'])} BYN")
    if snap.get("conditional_balance_cents") is not None:
        parts.append(f"с учётом допущений: {_format_money(snap['conditional_balance_cents'])} BYN")
    if len(parts) == 1 and item.get("assistant_message"):
        parts.append(item["assistant_message"])
    return "; ".join(parts)


def _extract_context_overrides(message, today):
    purpose_match = re.search(PURPOSE_FIELD, message, re.I)
    purpose_override = purpose_match[1].strip() if purpose_match else None
    body = message[:purpose_match.start()] if purpose_match else message
    # Remove turn numbers ("сообщение №1") and dates before extracting money overrides.
    cleaned = re.sub(r"\b(?:сообщени[еияю]|ход[еау]?)\s*(?:№|#)?\s*\d+\b", " ", body.casefold())
    cleaned = re.sub(r"(?:#|№)\s*\d+\b", " ", cleaned)
    cleaned = re.sub(rf"(?<![\d.]){DATE}(?![\d.])(?!\s*(?:{MONEY_UNIT})\b)", " ", cleaned)
    reserve_override = _read_number(cleaned, RESERVE)
    if reserve_override is not None and reserve_override < 0:
        raise ValueError("Резерв должен быть нулём или положительной суммой.")
    without_reserve = re.sub(rf"\b(?:{RESERVE})\s*[:=]?\s*{NUMBER}", " ", cleaned)
    amount_override = None
    for marker in (
        rf"\b(?:{EXPENSE}|расход\w*)\s*[:=]?\s*(?:ещ[её]\s+)?({NUMBER})",
        rf"\b(?:на|до)\s+(?:сумм[ауе]\s+)?({NUMBER})(?![\w/])",
        rf"\bсумм[ауе]?\s*[:=]?\s*({NUMBER})",
        rf"({NUMBER})\s*(?:{MONEY_UNIT})\b",
    ):
        hits = re.findall(marker, without_reserve)
        if hits:
            amount_override = _money(hits[-1])
            break
    if amount_override is not None and amount_override <= 0:
        raise PaymentAmountError("Сумма платежа должна быть больше нуля. Введите положительную сумму.")
    period_override = _period(body.casefold(), today)
    return {
        "purpose": purpose_override,
        "reserve_cents": reserve_override,
        "amount_cents": amount_override,
        "period": period_override,
    }


def _rewrite_forecast_query(base_query, message, overrides, today):
    updated = base_query
    if overrides["amount_cents"] is not None:
        amt = f"{_cents_to_cmd(overrides['amount_cents'])} BYN"
        if re.search(rf"\b(?:{EXPENSE})\s*[:=]?\s*(?:ещ[её]\s+)?{NUMBER}(?:\s*(?:{MONEY_UNIT})\b)?", updated, re.I):
            updated = re.sub(
                rf"(\b(?:{EXPENSE})\s*[:=]?\s*(?:ещ[её]\s+)?){NUMBER}(?:\s*(?:{MONEY_UNIT})\b)?",
                rf"\g<1>{amt}",
                updated,
                count=1,
                flags=re.I,
            )
        else:
            updated = f"{updated}. Сегодня заплачу {amt}"
    if overrides["reserve_cents"] is not None:
        res = f"{_cents_to_cmd(overrides['reserve_cents'])} BYN"
        if re.search(rf"\b(?:{RESERVE})\s*[:=]?\s*{NUMBER}(?:\s*(?:{MONEY_UNIT})\b)?", updated, re.I):
            updated = re.sub(
                rf"(\b(?:{RESERVE})\s*[:=]?\s*){NUMBER}(?:\s*(?:{MONEY_UNIT})\b)?",
                rf"\g<1>{res}",
                updated,
                count=1,
                flags=re.I,
            )
        else:
            updated = f"{updated}. Оставь {res}"
    _, new_end = overrides["period"]
    if new_end is not None:
        horizon_text = f"до {new_end:%d.%m.%Y}"
        if re.search(rf"\b(?:до|по)\s+(?:{DATE}|конца\s+(?:месяца|{MONTH}))", updated, re.I):
            updated = re.sub(
                rf"\b(?:до|по)\s+(?:{DATE}|конца\s+(?:месяца|{MONTH}))",
                horizon_text,
                updated,
                count=1,
                flags=re.I,
            )
        else:
            updated = f"Хватит ли {horizon_text}, {updated}"
    extra_events = [match[0] for match in re.finditer(PLAN_EVENT, message.casefold())]
    if extra_events:
        updated = f"{updated}. {'. '.join(extra_events)}"
    return updated


def _merge_llm_overrides(overrides, reasoning_plan):
    merged = {**overrides}
    raw_amount = reasoning_plan.get("amount_byn")
    if merged["amount_cents"] is None and isinstance(raw_amount, (int, float)) and not isinstance(raw_amount, bool):
        cents = _money(f"{Decimal(str(raw_amount)):.2f}")
        if cents <= 0:
            raise PaymentAmountError("Сумма платежа должна быть больше нуля. Введите положительную сумму.")
        merged["amount_cents"] = cents
    raw_reserve = reasoning_plan.get("reserve_byn")
    if merged["reserve_cents"] is None and isinstance(raw_reserve, (int, float)) and not isinstance(raw_reserve, bool):
        cents = _money(f"{Decimal(str(raw_reserve)):.2f}")
        if cents < 0:
            raise ValueError("Резерв должен быть нулём или положительной суммой.")
        merged["reserve_cents"] = cents
    raw_purpose = reasoning_plan.get("purpose")
    if merged["purpose"] is None and isinstance(raw_purpose, str) and raw_purpose.strip():
        merged["purpose"] = raw_purpose.strip()
    raw_horizon = reasoning_plan.get("horizon_date")
    if merged["period"][1] is None and isinstance(raw_horizon, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_horizon.strip()):
        merged["period"] = (None, date.fromisoformat(raw_horizon.strip()))
    return merged


def resolve_history_document_with_llm(url, conn, client_id, message, *, today=None, page_size=20,
                                      model_name="qwen3:4b", model_key=None):
    """Use the local LLM to match a non-standard repeat request against executed archive documents."""
    if not url:
        return None
    today = today or datetime.now(MINSK_ZONE).date()
    try:
        history = _executed_history(conn, client_id, today, page_size, [])
    except bank.BankError:
        return None
    if not history:
        return None
    lines = []
    by_id = {}
    for item in history[:30]:
        by_id[item["document_id"]] = item
        amt = f"{_format_money(item['amount_cents'])} BYN" if item.get("amount_cents") is not None else "—"
        lines.append(
            f"ID={item['document_id']} | дата={item.get('execution_date') or '—'} | "
            f"получатель={item.get('name') or '—'} (УНП {item.get('unp') or '—'}) | "
            f"сумма={amt} | назначение=«{_mask_account_numbers(item.get('purpose') or '')}»"
        )
    schema = {
        "type": "object",
        "properties": {
            "document_id": {"type": ["integer", "null"]},
            "amount_byn": {"type": ["number", "null"]},
            "purpose": {"type": ["string", "null"]},
        },
        "required": ["document_id"],
        "additionalProperties": False,
    }
    request = {
        "model": model_name,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Подбери подходящий исполненный платёж из архива клиента для запроса пользователя. "
                    "Можно опираться на назначение, сумму, дату, порядок или получателя. "
                    "Верни только JSON: document_id (или null, если однозначно подходящего документа нет), "
                    "и при явном изменении в запросе — amount_byn и purpose.\n\nАрхив:\n" + "\n".join(lines)
                ),
            },
            {"role": "user", "content": _mask_llm_text(message)},
        ],
        "stream": False,
        "temperature": 0,
        "max_tokens": 128,
        "response_format": {"type": "json_schema", "json_schema": {"name": "resolve_history_doc", "schema": schema}},
    }
    candidate = _call_local_llm(url, request, model_key=model_key, max_bytes=16384)
    if not isinstance(candidate, dict):
        return None
    doc_id = candidate.get("document_id")
    if type(doc_id) is not int or doc_id not in by_id:
        return None
    amount_cents = None
    raw_amount = candidate.get("amount_byn")
    if isinstance(raw_amount, (int, float)) and not isinstance(raw_amount, bool):
        try:
            parsed = _money(f"{Decimal(str(raw_amount)):.2f}")
            if parsed > 0:
                amount_cents = parsed
        except ValueError:
            pass
    purpose = candidate.get("purpose").strip() if isinstance(candidate.get("purpose"), str) and candidate.get("purpose").strip() else None
    return {"document": by_id[doc_id], "amount_cents": amount_cents, "purpose": purpose}


def execute_context_turn(conn, client_id, message, reasoning_plan, *, account=None, today=None, page_size=20,
                         forecast_events=None, active_draft=None):
    """Execute verified context recall or cross-turn modification based on earlier session messages."""
    today = today or datetime.now(MINSK_ZONE).date()
    resolved = reasoning_plan["resolved"]
    mode = reasoning_plan["mode"]
    if not resolved and active_draft:
        payment = active_draft.get("payment") or {}
        resolved = [{
            "turn_number": 0,
            "trace_id": active_draft.get("trace_id") or "",
            "intent": "history" if payment.get("source_document_id") else "saved_recipient",
            "user_message": "",
            "assistant_message": "",
            "snapshot": {
                "intent": "history" if payment.get("source_document_id") else "saved_recipient",
                "account": payment.get("account"),
                "amount_cents": payment.get("amount_cents"),
                "reserve_cents": payment.get("reserve_cents"),
                "purpose": payment.get("purpose"),
                "recipient_id": payment.get("recipient_id"),
                "recipient_name": payment.get("recipient_name"),
                "recipient_unp": payment.get("recipient_unp"),
                "document_id": payment.get("source_document_id"),
            },
        }]
    primary = resolved[0]
    snap = primary.get("snapshot") or {}

    base_steps = list(reasoning_plan["steps"])
    if not base_steps:
        turns_text = ", ".join(f"№{item['turn_number']}" for item in resolved)
        base_steps = [
            f"Шаг 1: Проверено окно контекста диалога ({reasoning_plan['history_turns_count']} сообщ. с начала чата).",
            f"Шаг 2: Найдено связанное обращение: сообщение {turns_text} ({_short_turn_label(primary)}).",
        ]

    chain_meta = {
        "mode": mode,
        "context_window_tokens": reasoning_plan["context_window_tokens"],
        "context_memory_mb": reasoning_plan["context_memory_mb"],
        "history_turns_count": reasoning_plan["history_turns_count"],
        "referenced_turns": [item["turn_number"] for item in resolved if item["turn_number"] > 0],
        "referenced_summaries": [
            {
                "turn_number": item["turn_number"],
                "trace_id": item["trace_id"],
                "summary": _short_turn_label(item),
            }
            for item in resolved
            if item["turn_number"] > 0
        ],
        "changes": [],
        "steps": base_steps,
        "source": "llm_context" if reasoning_plan["llm_used"] else "server_context",
    }

    picked_doc_id = _resolve_list_document_id(
        primary,
        target_document_id=reasoning_plan.get("target_document_id"),
        target_item_index=reasoning_plan.get("target_item_index"),
        message=message,
    ) if len(resolved) == 1 else None

    if mode == "recall":
        doc_id = picked_doc_id or (snap.get("document_id") if len(resolved) == 1 else None)
        actions = [{"type": "open_document", "document_id": doc_id}] if doc_id else []
        if len(base_steps) < 3:
            chain_meta["steps"] = [
                *base_steps,
                f"Шаг {len(base_steps) + 1}: Извлечены проверенные серверные данные без изменения банковского состояния.",
            ]
        llm_answer = reasoning_plan.get("answer")
        if isinstance(llm_answer, str) and llm_answer.strip():
            recall_text = _mask_account_numbers(llm_answer.strip())
        else:
            recall_text = "\n".join(_describe_turn_facts(item) for item in resolved)
        return _result(
            "context_recall",
            recall_text,
            data={"recalled_turns": [item["turn_number"] for item in resolved], "reasoning_chain": chain_meta},
            actions=actions,
            facts=[{
                "event": "context.reasoning_chain",
                "mode": "recall",
                "referenced_turns": chain_meta["referenced_turns"],
                "referenced_trace_ids": [item["trace_id"] for item in resolved if item.get("trace_id")],
                "steps": chain_meta["steps"],
                "context_window_tokens": chain_meta["context_window_tokens"],
            }],
        )

    try:
        overrides = _merge_llm_overrides(_extract_context_overrides(message, today), reasoning_plan)
    except PaymentAmountError as error:
        return _result(
            "clarification", str(error),
            data={"reasoning_chain": chain_meta},
            facts=[{"event": "input.invalid"}],
        )
    except ValueError as error:
        return _result(
            "clarification", str(error),
            data={"reasoning_chain": chain_meta},
            facts=[{"event": "input.invalid"}],
        )

    target_intent = snap.get("intent")
    effective_account = account or snap.get("account")
    seed_context = {}
    changes = []

    source_doc = None
    if picked_doc_id is not None:
        try:
            executed = _executed_history(conn, client_id, today, page_size, [])
            source_doc = next((doc for doc in executed if doc["document_id"] == picked_doc_id), None)
        except bank.BankError:
            source_doc = None

    wants_forecast = (
        reasoning_plan.get("operation") == "forecast"
        or target_intent == "forecast"
        or (mode == "modify" and bool(_has_recurrence(message) or re.search(r"\b(?:бюджет|прогноз|остаток\s+к)\b", message.casefold())))
    )
    if target_intent == "forecast" and snap.get("query") and reasoning_plan.get("operation") in {None, "forecast", "recall"}:
        if overrides["amount_cents"] is not None and snap.get("amount_cents") != overrides["amount_cents"]:
            old_amt = f"{_format_money(snap['amount_cents'])} BYN" if snap.get("amount_cents") is not None else "не задано"
            changes.append(f"Расход: {old_amt} → {_format_money(overrides['amount_cents'])} BYN")
        if overrides["reserve_cents"] is not None and snap.get("reserve_cents") != overrides["reserve_cents"]:
            old_res = f"{_format_money(snap['reserve_cents'] or 0)} BYN"
            changes.append(f"Резерв: {old_res} → {_format_money(overrides['reserve_cents'])} BYN")
        if overrides["period"][1] is not None:
            changes.append(f"Горизонт: {snap.get('horizon') or 'не задан'} → {overrides['period'][1].isoformat()}")
        modified_command = _rewrite_forecast_query(snap["query"], message, overrides, today)
        effective_intent = "forecast"
    elif wants_forecast and (source_doc is not None or snap.get("amount_cents") is not None or overrides["amount_cents"] is not None):
        effective_amount = (
            overrides["amount_cents"]
            if overrides["amount_cents"] is not None
            else (source_doc["amount_cents"] if source_doc else snap.get("amount_cents"))
        )
        effective_reserve = overrides["reserve_cents"] if overrides["reserve_cents"] is not None else (snap.get("reserve_cents") or 0)
        _, new_end = overrides["period"]
        if _has_recurrence(message) or re.search(r"\b(?:бюджет|план\w*|по\s+неделям|по\s+месяцам)\b", message.casefold()):
            modified_command = message
            if effective_reserve and not re.search(rf"\b(?:{RESERVE})\b", modified_command.casefold()):
                modified_command += f". Оставь {_cents_to_cmd(effective_reserve)} BYN"
            if effective_amount:
                seed_context["seeded_forecast_amount"] = effective_amount
                seed_context["seeded_forecast_label"] = (
                    (source_doc.get("name") if source_doc else snap.get("recipient_name")) or "Платёж"
                )
                changes.append(f"Учтённый платёж: {_format_money(effective_amount)} BYN")
        else:
            horizon_text = f"до {new_end:%d.%m.%Y}" if new_end is not None else "сегодня"
            parts = [f"Хватит ли {horizon_text}"]
            if effective_amount:
                parts[0] += f", если сегодня заплачу {_cents_to_cmd(effective_amount)} BYN"
            if effective_reserve:
                parts.append(f"Оставь {_cents_to_cmd(effective_reserve)} BYN")
            modified_command = ". ".join(parts)
            if effective_amount:
                changes.append(f"Предполагаемый расход: {_format_money(effective_amount)} BYN")
        effective_intent = "forecast"
    elif source_doc is not None:
        effective_amount = overrides["amount_cents"] if overrides["amount_cents"] is not None else source_doc["amount_cents"]
        effective_reserve = overrides["reserve_cents"] if overrides["reserve_cents"] is not None else 0
        effective_purpose = overrides["purpose"] if overrides["purpose"] is not None else source_doc["purpose"]
        recipient_token = source_doc.get("unp") or source_doc.get("name") or ""
        if not recipient_token:
            return _result(
                "clarification",
                "В выбранном документе недостаточно данных получателя. Укажите получателя и сумму явно.",
                data={"reasoning_chain": chain_meta},
                facts=[{"event": "context.insufficient"}],
            )
        if overrides["amount_cents"] is not None and overrides["amount_cents"] != source_doc["amount_cents"]:
            changes.append(f"Сумма: {_format_money(source_doc['amount_cents'])} BYN → {_format_money(overrides['amount_cents'])} BYN")
        if overrides["reserve_cents"] is not None:
            changes.append(f"Резерв: {_format_money(overrides['reserve_cents'])} BYN")
        if overrides["purpose"] is not None and overrides["purpose"] != source_doc.get("purpose"):
            changes.append(f"Назначение: «{source_doc.get('purpose') or '—'}» → «{overrides['purpose']}»")
        if not changes:
            changes.append(f"Документ из списка: №{source_doc['document_id']} ({source_doc.get('name') or recipient_token})")
        effective_intent = "history"
        seed_context["_seeded"] = True
        seed_context["selected_document"] = source_doc["document_id"]
        parts = [f"Повтори платёж {recipient_token}"]
        if effective_amount is not None:
            parts.append(f"на {_cents_to_cmd(effective_amount)} BYN")
        if effective_reserve:
            parts.append(f"оставь {_cents_to_cmd(effective_reserve)} BYN")
        modified_command = ", ".join(parts)
        if effective_purpose:
            modified_command += f", назначение: {effective_purpose}"
    elif target_intent == "find_transactions" and re.search(r"\b(?:найд|покаж|истор|период|за\s+)\b", message.casefold()) and overrides["amount_cents"] is None:
        recipient_token = snap.get("recipient_unp") or snap.get("recipient_name") or ""
        start, end = overrides["period"]
        if start and end:
            changes.append(f"Период: с {start:%d.%m.%Y} по {end:%d.%m.%Y}")
            period_text = f"с {start:%d.%m.%Y} по {end:%d.%m.%Y}"
        else:
            period_text = ""
        modified_command = f"Найди платёж {recipient_token} {period_text}".strip()
        effective_intent = "find_transactions"
    elif target_intent in {"history", "saved_recipient", "find_transactions", "check_recipient"}:
        effective_amount = overrides["amount_cents"] if overrides["amount_cents"] is not None else snap.get("amount_cents")
        effective_reserve = overrides["reserve_cents"] if overrides["reserve_cents"] is not None else (snap.get("reserve_cents") or 0)
        effective_purpose = overrides["purpose"] if overrides["purpose"] is not None else snap.get("purpose")
        recipient_token = reasoning_plan.get("recipient_query") or snap.get("recipient_unp") or snap.get("recipient_name") or ""
        if not recipient_token:
            return _result(
                "clarification",
                "В выбранном раннем сообщении недостаточно данных получателя. Укажите получателя и сумму явно.",
                data={"reasoning_chain": chain_meta},
                facts=[{"event": "context.insufficient"}],
            )
        if overrides["amount_cents"] is not None:
            old_amt = f"{_format_money(snap['amount_cents'])} BYN" if snap.get("amount_cents") is not None else "не задана"
            changes.append(f"Сумма: {old_amt} → {_format_money(overrides['amount_cents'])} BYN")
        if overrides["reserve_cents"] is not None:
            changes.append(f"Резерв: {_format_money(snap.get('reserve_cents') or 0)} BYN → {_format_money(overrides['reserve_cents'])} BYN")
        if overrides["purpose"] is not None:
            changes.append(f"Назначение: «{snap.get('purpose') or '—'}» → «{overrides['purpose']}»")

        if target_intent == "saved_recipient" or (target_intent == "check_recipient" and overrides["purpose"]):
            effective_intent = "saved_recipient"
            if snap.get("recipient_id") is not None and not reasoning_plan.get("recipient_query"):
                seed_context["_seeded"] = True
                seed_context["selected_recipient"] = snap["recipient_id"]
            parts = [f"Оплати {_cents_to_cmd(effective_amount)} BYN" if effective_amount else "Подготовь платёж", f"для {recipient_token}"]
        else:
            effective_intent = "history"
            if snap.get("document_id") is not None and not reasoning_plan.get("recipient_query"):
                seed_context["_seeded"] = True
                seed_context["selected_document"] = snap["document_id"]
            parts = [f"Повтори платёж {recipient_token}"]
            if effective_amount is not None:
                parts.append(f"на {_cents_to_cmd(effective_amount)} BYN")
        if effective_reserve:
            parts.append(f"оставь {_cents_to_cmd(effective_reserve)} BYN")
        modified_command = ", ".join(parts)
        if effective_purpose:
            modified_command += f", назначение: {effective_purpose}"
    else:
        return _result(
            "clarification",
            f"Сообщение №{primary['turn_number']} не содержит изменяемого платежа или прогноза. Уточните, какой платёж или расчёт нужно изменить.",
            data={"reasoning_chain": chain_meta},
            facts=[{"event": "context.unmodifiable"}],
        )

    chain_meta["changes"] = changes
    if changes and len(base_steps) < 5:
        base_steps.append(f"Шаг {len(base_steps) + 1}: Применены изменения ({'; '.join(changes)}) с повторной банковской проверкой.")
        chain_meta["steps"] = base_steps

    outcome = handle_chat(
        conn, client_id, modified_command,
        account=effective_account, context=seed_context or None,
        intent=effective_intent, today=today, page_size=page_size,
        forecast_events=forecast_events, active_draft=active_draft,
    )
    outcome.setdefault("data", {})["reasoning_chain"] = chain_meta
    outcome["facts"] = [
        {
            "event": "context.reasoning_chain",
            "mode": "modify",
            "referenced_turns": chain_meta["referenced_turns"],
            "referenced_trace_ids": [item["trace_id"] for item in resolved if item.get("trace_id")],
            "changes": changes,
            "steps": chain_meta["steps"],
            "context_window_tokens": chain_meta["context_window_tokens"],
        },
        *outcome.get("facts", []),
    ]
    return outcome
