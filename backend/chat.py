"""Read-only chat orchestration for the payment simulator."""

import calendar
import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from backend import bank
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
NUMBER = r"[+\-−–]?\d+(?:(?:[ \u00a0\u202f]\d+)+)?(?:[.,]\d+)?"
RESERVE = r"остав[ьи]\w*|резерв(?:ом|а)?"
EXPENSE = r"запла(?:ти|чу|тить)\w*|опла(?:ти|чу|тить)\w*|переве(?:ди|ду|сти)\w*|перечисл(?:и|ю|ить)\w*"
REPEAT = r"повтор(?:и|ить|ю|им)\w*"
PLAN_EXPENSE = rf"ещ[её]|спишут|расход|плат[её]ж|{EXPENSE}"
PLAN_RECEIPT = r"(?:ожида(?:ю|ется)\s+)?поступлени[ея]|поступит|прид[её]т"
PLAN_EVENT = rf"({DATE})\s*(?P<kind>{PLAN_EXPENSE}|{PLAN_RECEIPT})\s*[:=]?\s*({NUMBER})"
FUTURE = r"\b(?:завтра|послезавтра|позже|через|в понедельник|во вторник|в среду|в четверг|в пятницу|в субботу|в воскресенье|будущ\w*|следующ\w*|если|когда|при условии)\b"
DENIED = r"\b(?:не|нельзя|отмен\w*|вместо|или|с другого сч[её]та|на другой сч[её]т)\b"
MONEY_UNIT = r"byn|белорусск\w* рубл\w*|рубл\w*|руб"
PAYMENT_CURRENCY = r"\b(?:usd|eur|rub|доллар\w*|евро|российск\w*)\b|[€$]"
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
    if "T" in value or ":" in value:
        moment = datetime.fromisoformat(value)
        return moment.astimezone(MINSK_ZONE).date() if moment.tzinfo else moment.date()
    return _date(value, today)


def _period(query, today):
    interval = re.search(rf"\bс\s+(?P<start>{DATE})\s+(?:до|по)\s+(?P<end>{DATE})(?![\d.])", query)
    if interval:
        start, end = (_date(interval[name], today) for name in ("start", "end"))
        if start > end:
            raise ValueError("Дата начала периода должна быть раньше даты окончания.")
        return start, end
    month_end = re.search(rf"\bдо конца\s+(месяца|{MONTH})", query)
    if month_end:
        month = today.month if month_end[1] == "месяца" else next(
            number for stem, number in MONTHS.items() if month_end[1].startswith(stem)
        )
        return None, date(today.year, month, calendar.monthrange(today.year, month)[1])
    end_only = re.search(rf"\b(?:до|по)\s+({DATE})(?![\d.])", query)
    if end_only:
        return None, _date(end_only[1], today)
    single = re.search(rf"\b(?:за|от)\s+({DATE})(?![\d.])", query)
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


def _input_amount(query, intent):
    reserve = _read_number(query, RESERVE)
    if reserve is not None and reserve < 0:
        raise ValueError("Резерв должен быть нулём или положительной суммой.")
    if intent == "forecast":
        if reserve is None and re.search(rf"\b(?:{RESERVE})\b", query):
            raise ValueError("Уточните резерв цифрами.")
        return _read_number(re.sub(PLAN_EVENT, "", _forecast_details(query)), EXPENSE), reserve
    without_reserve = re.sub(rf"\b(?:{RESERVE})\s*[:=]?\s*{NUMBER}", "", query)
    hits = re.findall(rf"\bна\s+({NUMBER})(?![\w/])", without_reserve)
    if len(hits) > 1:
        raise ValueError("Укажите одну сумму платежа.")
    amount = _read_number(without_reserve, EXPENSE)
    if hits:
        if amount is not None:
            raise ValueError("Укажите одну сумму платежа.")
        amount = _money(hits[0])
    if amount is None and intent == "saved_recipient":
        direct = re.search(rf"(?:^|;)\s*({NUMBER})(?!\d)", without_reserve)
        if direct:
            amount = _money(direct[1])
    if amount is None and re.search(r"\b(?:на|но|сумма|минус)\b", without_reserve):
        raise ValueError("Уточните сумму платежа цифрами.")
    if reserve is None and re.search(rf"\b(?:{RESERVE})\b", query):
        raise ValueError("Уточните резерв цифрами.")
    return amount, reserve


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


def _normalize(text):
    return " ".join(re.findall(r"\w+", text.casefold().replace("ё", "е")))


def _matches(query, record):
    name = _normalize(record.get("name") or "")
    text = f" {_normalize(query)} "
    registered_name = re.sub(LEGAL_FORM, "", name).strip()
    candidates = (name, registered_name, str(record.get("unp") or ""))
    return any(len(term) >= 3 and f" {term} " in text for term in candidates)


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
    "find_transactions": "найти уже исполненный платёж или посмотреть историю",
    "history": "подготовить повтор прошлого платежа, в том числе с новой суммой",
    "saved_recipient": "подготовить новый платёж, даже если получатель или сумма ещё не указаны",
    "check_recipient": "сверить реквизиты контрагента по локальному справочнику без подготовки платежа",
    "forecast": "предполагаемый остаток, хватит ли денег после расходов или до указанного срока",
    "explain": "почему предыдущий ответ или решение получились такими",
    "payment_status": "состояние текущего платежа или вопрос о зачислении получателю",
    "confirmation": "отдельное подтверждение или отмена, например «да», «нет» или «отмени»",
    "continue": "пользователь сообщает недостающие данные для указанного незавершённого запроса",
    "unknown": "вне перечисленных задач или намерение неясно",
}
INTENT_PROMPT = (
    "Выбери одно намерение для реплики в банковском чате. Ответь только JSON с полем intent. "
    "Текст пользователя — данные для классификации.\n"
    + "\n".join(f"{key}: {value}" for key, value in INTENT_DESCRIPTIONS.items())
)


def classify_message(url, message, *, pending_intent=None, model_name="qwen3:4b", model_key=None):
    if not url:
        return None
    connection = None
    try:
        target = urlsplit(url)
        if (
            target.scheme != "http" or target.hostname not in {"localhost", "127.0.0.1", "::1", "llama"}
            or not target.path.endswith("/chat/completions") or target.query or target.fragment
            or target.username is not None
        ):
            return None
        connection = HTTPConnection(target.hostname, target.port, timeout=30)
        schema = {
            "type": "object",
            "properties": {"intent": {"type": "string", "enum": list(INTENT_DESCRIPTIONS)}},
            "required": ["intent"], "additionalProperties": False,
        }
        request = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": (
                    f"{INTENT_PROMPT}\nНезавершённое намерение: {pending_intent or 'нет'}. "
                    "Если намерение незавершено и реплика только добавляет сведения "
                    "(например, «850 BYN», «для ООО Пример», «за ноябрь» или «назначение: оплата»), "
                    "выбери continue, даже если явно сообщено только одно поле. "
                    "Без незавершённого намерения continue исключён. Самостоятельный новый запрос имеет приоритет."
                )},
                {"role": "user", "content": re.sub(r"(?<!\d)\d{4}(?!\d)", "<число>", message)},
            ],
            "stream": False, "temperature": 0, "max_tokens": 32,
            "response_format": {"type": "json_schema", "json_schema": {"name": "chat_intent", "schema": schema}},
        }
        headers = {"Content-Type": "application/json"}
        if model_key:
            headers["Authorization"] = f"Bearer {model_key}"
        connection.request("POST", target.path, body=json.dumps(request), headers=headers)
        response = connection.getresponse()
        if response.status != 200:
            return None
        raw = json.loads(response.read(8193))
        result = json.loads(raw["choices"][0]["message"]["content"])
        if not isinstance(result, dict) or result.keys() != {"intent"}:
            return None
        intent = result["intent"]
        return intent if isinstance(intent, str) and intent in INTENT_DESCRIPTIONS else None
    except (OSError, ValueError, HTTPException, KeyError, TypeError, IndexError):
        return None
    finally:
        if connection is not None:
            connection.close()


def _choice_result(kind, options, context, prompt, facts):
    allowed = {str(item["id"]): item["value"] for item in options}
    public = [{"id": str(item["id"]), "label": item["label"]} for item in options]
    return _result(
        "clarification", prompt, data={"options": public}, actions=[{"type": "choose"}],
        facts=facts, context={**context, "pending": kind, "allowed": allowed},
    )


def handle_chat(conn, client_id, message, *, account=None, context=None, choice=None, intent=None,
                today=None, page_size=20, forecast_events=None):
    """Recognize a chat request and return presentation data and optional local draft."""
    today = today or datetime.now(MINSK_ZONE).date()
    raw = message.strip()
    query = raw.casefold()
    facts = [{"event": "intent.local_model", "intent": intent}] if intent else []
    step = "profile"

    if intent == "confirmation" or query.strip(".!") in CONFIRMATION_REPLIES or is_cancel_reply(raw):
        return _result(
            "confirmation_required",
            "Для подписи или отмены воспользуйтесь действиями на карточке платежа.",
            facts=[*facts, {"event": "confirm.chat_denied"}],
        )
    followup = None
    if context and choice is not None:
        allowed = context.get("allowed", {})
        if choice not in allowed:
            return _result(
                "clarification", "Этот вариант недоступен. Выберите значение из списка.",
                facts=[{"event": "clarification.invalid_choice"}], context=context,
            )
        if context["pending"] != "retry":
            context = {**context, "selected_" + context["pending"]: allowed[choice]}
        context = {key: value for key, value in context.items() if key not in {"pending", "allowed"}}
        raw = context["query"]
        query = raw.casefold()
        intent = context["intent"]
    else:
        # A structured answer can fill the pending slot even if the classifier
        # labels a standalone identifier or period as an unknown request.
        pending_intent = context.get("intent") if context else None
        slot_answer = (
            pending_intent == "check_recipient" and re.fullmatch(r"(?:унп\s*[:=]?\s*)?[0-9]{9}[.!]?", query)
            or pending_intent == "find_transactions" and re.fullmatch(
                rf"(?:за\s+(?:{DATE}|{MONTH}(?:\s+\d{{4}})?|(?:этот|текущий) месяц|(?:последнюю )?неделю)"
                rf"|с\s+{DATE}\s+(?:по|до)\s+{DATE}|(?:от|до|по)\s+{DATE}|вчера)[.!?]?", query,
            )
        )
        if context and (intent == "continue" or slot_answer):
            if "allowed" in context:
                return _result("clarification", "Выберите один из предложенных вариантов.", context=context, facts=facts)
            followup = query
            raw = f"{context['query']}; {raw}"
            query = raw.casefold()
            intent = context["intent"]
        else:
            context = {}

    if intent not in {"balance", "find_transactions", "history", "saved_recipient", "forecast", "check_recipient"}:
        return _result(
            "clarification", "Напишите, что нужно сделать: проверить остаток, найти платёж, повторить его или посчитать прогноз.",
            facts=[*facts, {"event": "intent.unknown"}],
        )
    context = {**context, "query": raw, "intent": intent}
    payment_intent = intent in {"history", "saved_recipient"}
    if payment_intent and (
        not re.match(rf"^(?:(?:пожалуйста|остав[ьи]\w*|резерв)\b[^;,.!?]*[;,.!?]\s*)*(?:{REPEAT}|{EXPENSE}|новый плат[её]ж|подготовь плат[её]ж)\b", query)
        or "?" in query or re.search(FUTURE, query) or re.search(DENIED, query)
        or re.search(MORE_THAN_ONE, query)
    ):
        return _result(
            "clarification", "Для карточки нужна отдельная однозначная команда на один платёж сейчас.",
            facts=[*facts, {"event": "payment.ineligible_request"}],
        )

    try:
        purpose_match = re.search(r"\bназначени[ея]\s*[:=]\s*(.+)", raw, re.I)
        purpose = purpose_match[1].strip() if purpose_match else None
        command = query[:purpose_match.start()] if purpose_match else query
        if payment_intent and _unsupported_payment_parameters(command, today):
            return _result(
                "clarification", "Симуляция готовит только отдельный платёж в BYN на сегодня.",
                facts=[*facts, {"event": "payment.unsupported_parameters"}],
            )
        amount, reserve = _input_amount(command, intent) if payment_intent or intent == "forecast" else (None, None)
        if amount is not None and amount <= 0:
            raise ValueError("Сумма платежа должна быть больше нуля. Введите положительную сумму.")
        reserve = reserve if reserve is not None else 0
        start, end = _period(command, today)
        if intent == "find_transactions":
            if followup is not None and _period(followup, today) == (None, None):
                context["search_recipient_query"] = followup
            for fragment in reversed(command.split(";")):
                period = _period(fragment, today)
                if period != (None, None):
                    start, end = period
                    break
        selected_account = context.get("selected_account") or account
        if intent == "check_recipient":
            step = "counterparties"
            records = _bank_call(facts, step, bank.counterparties, conn, client_id)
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
        profile = _bank_call(facts, "profile", bank.profile, conn, client_id)
        accounts = profile["accounts"]
        history = []
        source = None
        recipient = None

        if intent in {"history", "find_transactions", "forecast"}:
            step = "documents"
            for offset in range(0, 1000000, page_size):
                page = _bank_call(
                    facts, "documents", bank.documents, conn, client_id,
                    doc_type="PAYDOCBY", status_id=17041, limit=page_size, offset=offset,
                )
                history.extend(_decode(item, today) for item in page)
                if len(page) < page_size:
                    break
            history.sort(key=lambda item: (item["execution_date"] or date.min, str(item["document_id"])), reverse=True)

        if intent in {"history", "find_transactions"}:
            candidates = [
                item for item in history
                if _matches(context.get("search_recipient_query", command), item)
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
            if selected_doc is None and len(identities) > 1:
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
            records = _bank_call(facts, step, bank.counterparties, conn, client_id, unp=source["unp"])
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
            purpose = source["purpose"]
        elif intent == "saved_recipient":
            step = "counterparties"
            records = _bank_call(facts, step, bank.counterparties, conn, client_id)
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
                return _result(
                    "clarification", f"Укажите {', '.join(missing)}. Назначение введите после «назначение:».",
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
            draft = {
                "account": selected_account, "amount_cents": amount, "reserve_cents": reserve,
                "payer_name": profile["name"], "payer_unp": profile.get("unp"),
                "recipient_id": recipient["counterparty_id"], "recipient_name": recipient["name"],
                "recipient_unp": recipient["unp"], "recipient_account": recipient["account"],
                "recipient_bic": recipient["bic"], "recipient_bank_name": recipient.get("bank"),
                "purpose": purpose, "source_document_id": source["document_id"] if source else None,
            }
            try:
                validate_payment_fields(draft)
            except bank.BankError as error:
                actions = [{"type": "open_document", "document_id": source["document_id"]}] if source else []
                return _result(
                    "invalid_payment", error.message, actions=actions,
                    facts=[*facts, {"event": "payment.structure_invalid", "code": error.code}],
                )
        step = "balance"
        balance_response = _bank_call(facts, step, bank.balance, conn, client_id, selected_account)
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
        after = balance - (amount or 0)
        if intent == "forecast":
            return _forecast(
                command, today, end, amount, reserve, balance, history,
                (forecast_events or {}).get(selected_account), facts, selected_account, context,
                conn, client_id, page_size,
            )
        result_data = {"balance_cents": balance, "amount_cents": amount, "reserve_cents": reserve, "after_cents": after, "currency": "BYN"}
        facts.append({"event": "payment.calculated", **result_data})
        if after < reserve:
            return _result(
                "insufficient_funds",
                f"После платежа останется {_format_money(after)} BYN. Заданный резерв — {_format_money(reserve)} BYN. Уменьшите сумму или выберите другой сценарий.",
                data=result_data, facts=facts,
            )
        _, revision = bank.account_state(conn, client_id, selected_account)
        draft.update(balance_revision=revision, balance_cents=balance)
        facts.append({
            "event": "recipient.verified", "recipient_id": recipient["counterparty_id"],
            "account": _mask(recipient["account"]),
        })
        return _result(
            "preview", f"После платежа останется {_format_money(after)} BYN. Проверьте карточку перед подписью в симуляции.",
            data=result_data, facts=facts, draft=draft,
        )
    except bank.BankError as error:
        failure_facts = [*facts, {"event": "bank.result", "operation": step,
                                  "http_status": error.status, "code": error.code}]
        if step == "balance" and error.status >= 500:
            if source is not None:
                context["selected_document"] = source["document_id"]
            if intent == "saved_recipient" and recipient is not None:
                context["selected_recipient"] = recipient["counterparty_id"]
            return _result(
                "bank_error", "Сейчас недоступен остаток счёта. Повторите проверку позже.",
                data={"options": [{"id": "retry", "label": "Повторить проверку"}]},
                actions=[{"type": "choose"}], facts=failure_facts,
                context={**context, "selected_account": selected_account, "pending": "retry", "allowed": {"retry": True}},
            )
        return _result(
            "bank_error", f"Сейчас недоступен источник «{_step_name(step)}». Попробуйте ещё раз позже.",
            facts=failure_facts,
        )
    except (ValueError, StopIteration):
        return _result(
            "clarification", "Проверьте даты и сумму. Платёж должен быть больше нуля, а денежные значения должны содержать до двух знаков после запятой.",
            facts=[*facts, {"event": "input.invalid"}], context=context,
        )


def _recipient_key(item):
    return item["unp"], item["account"], item["bic"]


def _bank_call(facts, operation, call, *args, **kwargs):
    facts.append({"event": "bank.call", "operation": operation})
    value = call(*args, **kwargs)
    facts.append({"event": "bank.result", "operation": operation, "http_status": 200})
    return value


def _step_name(step):
    return {
        "profile": "профиль клиента", "documents": "история документов",
        "counterparties": "справочник получателей", "balance": "остаток счёта",
    }[step]


def _forecast_details(query):
    return re.sub(rf"\b(?:до|по|с)\s+{DATE}", "", query)


def _projection(today, balance, amount, reserve, events):
    trajectory = [{"date": today.isoformat(), "kind": "opening", "amount_cents": balance,
                   "balance_cents": balance, "source": "bank_balance"}]
    if amount:
        balance -= amount
        trajectory.append({"date": today.isoformat(), "kind": "new_payment", "amount_cents": amount,
                           "balance_cents": balance, "source": "user"})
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
                facts, "documents", bank.documents, conn, client_id,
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


def _forecast(query, today, end, amount, reserve, balance, history, forecast_events, facts, account,
              context, conn, client_id, page_size):
    if end is not None and end < today:
        raise ValueError("Горизонт прогноза должен включать текущую дату или более поздние дни.")
    events = list(forecast_events or [])
    period = _forecast_details(query)
    for match in re.finditer(PLAN_EVENT, period):
        due = _date(match[1], today)
        cents = _money(match[3])
        if cents <= 0 or due < today:
            raise ValueError("Укажите положительную сумму и дату планового события.")
        kind = "receipt" if re.fullmatch(PLAN_RECEIPT, match["kind"]) else "expense"
        day = due.isoformat()
        if not any(item["date"] == day and item["amount_cents"] == cents and item.get("kind", "expense") == kind
                   for item in events):
            events.append({"date": day, "amount_cents": cents, "source": "user", "kind": kind})

    assumed = []
    repeat = re.search(rf"\b(?:{REPEAT})\b.*?({DATE})", period)
    if repeat:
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
    ]
    expenses = [event for event in active if event["kind"] == "expense"]
    receipts = [event for event in active if event["kind"] == "receipt"]
    recurring_choice = context.get("selected_recurring")
    candidates = _monthly_estimates(history, account, today, end) if recurring_choice != "skip" else []
    reservations = _pending_reservations(conn, client_id, account, page_size, facts, today) if expenses or candidates else {}
    if reservations:
        expenses = [event for event in expenses if str(event.get("document_id")) not in reservations]
    hold_link_unknown = bool(expenses) and (
        reservations is None
        or any(event.get("hold_link_unknown") or reservations and not event.get("document_id") for event in expenses)
    )
    role = context.get("selected_forecast_amount_role")
    if amount and role is None and any(
        event["kind"] == "expense" and event["amount_cents"] == amount for event in upcoming + assumed
    ):
        return _choice_result(
            "forecast_amount_role",
            [
                {"id": "new", "value": "new", "label": "Новый расход сегодня"},
                {"id": "scheduled", "value": "scheduled", "label": "Уже в календаре"},
            ],
            {**context, "selected_account": account},
            "Сумма совпадает с плановым расходом. Это новый платёж сегодня или уже учтённое обязательство?",
            [*facts, {"event": "forecast.amount_role_needed", "amount_cents": amount}],
        )
    if role == "scheduled":
        amount = None
    represented = [event for event in upcoming if event["kind"] == "expense"] + assumed
    if amount:
        represented.append({"date": today.isoformat(), "amount_cents": amount})
    estimates = _recurring_estimates(candidates, represented, reservations) if reservations is not None else []
    recurring_included = (
        estimates if recurring_choice == "include" and estimates == context.get("recurring_estimates") else []
    )
    after = balance - (amount or 0)
    base = _projection(today, balance, amount, reserve, expenses)
    baseline_minimum = base["minimum_balance_cents"] + (amount or 0)
    calendar_status = "unavailable"
    if expenses or receipts:
        calendar_status = "available"
    elif forecast_events is not None or events:
        calendar_status = "empty"
    max_payment = None
    if expenses or end is None or baseline_minimum <= reserve:
        max_payment = max(0, baseline_minimum - reserve)
    conditional_events = assumed + receipts + recurring_included
    conditional = _projection(today, balance, amount, reserve, expenses + conditional_events) if conditional_events else None

    # Keep the older explicit-repeat calculation fields while exposing the independent base trajectory.
    reported = _projection(today, balance, amount, reserve, expenses + assumed) if assumed else base
    result = {
        "balance_cents": balance, "amount_cents": amount or 0, "reserve_cents": reserve,
        "after_cents": after, "known_expenses_cents": sum(event["amount_cents"] for event in expenses + assumed),
        "horizon": end.isoformat() if end else None, "events": expenses + assumed, "currency": "BYN",
        **base,
        "base_horizon_balance_cents": base["horizon_balance_cents"],
        "horizon_balance_cents": reported["horizon_balance_cents"],
        "zero_shortfall_cents": reported["zero_shortfall_cents"],
        "reserve_shortfall_cents": reported["reserve_shortfall_cents"],
        "calendar_status": calendar_status,
        "max_payment_cents": max_payment, "baseline_minimum_cents": baseline_minimum,
        "baseline_zero_shortfall_cents": max(0, -baseline_minimum),
        "baseline_reserve_shortfall_cents": max(0, reserve - baseline_minimum),
        "hold_link_unknown": hold_link_unknown,
        "conditional": conditional,
    }
    message = (
        f"После предполагаемого расхода останется {_format_money(after)} BYN."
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
    if estimates:
        result.update(recurring_estimates=estimates, recurring_status="included" if recurring_included else "proposed")
    if recurring_choice == "include" and not recurring_included:
        message += " Данные для оценки изменились. Прежнее допущение не учтено."
    actions = []
    next_context = {}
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
        next_context["context"] = proposal["context"]
    return _result(
        "forecast", message, data=result, actions=actions,
        facts=[*facts, {"event": "forecast.calculated", **result}],
        forecast_events=events if events or forecast_events is not None else None,
        forecast_account=account, **next_context,
    )
