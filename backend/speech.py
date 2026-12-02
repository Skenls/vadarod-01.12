"""Local offline Whisper speech-to-text forwarding client."""

from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4


ALLOWED_SPEECH_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "whisper"})
MAX_AUDIO_BYTES = 25 * 1024 * 1024
ALLOWED_EXTENSIONS = frozenset({".webm", ".m4a", ".mp4", ".ogg", ".opus", ".wav", ".mp3", ".aac"})


class SpeechUnavailableError(RuntimeError):
    def __init__(self, detail: str, status: int = 503):
        super().__init__(detail)
        self.detail = detail
        self.status = status


def _clean_filename(filename: str | None) -> str:
    stem = Path(filename or "voice.webm").name or "voice.webm"
    suffix = Path(stem).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        suffix = ".webm"
    return f"voice{suffix}"


def _encode_multipart(filename: str, content_type: str, payload: bytes, fields: dict[str, str]):
    boundary = f"----vadarodSpeech{uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )
    safe_type = (content_type or "audio/webm").split(";")[0].strip() or "audio/webm"
    chunks.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {safe_type}\r\n\r\n".encode("utf-8")
    )
    chunks.append(payload)
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return boundary, b"".join(chunks)


def transcribe_audio(
    base_url: str | None,
    payload: bytes,
    *,
    filename: str | None = None,
    content_type: str | None = None,
    language: str = "ru",
    timeout: float = 90.0,
) -> dict:
    """Send recorded audio to local Whisper service without leaving loopback/Docker network."""
    if not payload:
        raise SpeechUnavailableError("Запись пуста. Повторите голосовой ввод.", status=422)
    if len(payload) > MAX_AUDIO_BYTES:
        raise SpeechUnavailableError("Аудиозапись слишком большая (максимум 25 МБ).", status=413)
    if not base_url:
        raise SpeechUnavailableError("Локальный сервис распознавания речи Whisper не настроен.")
    endpoint = f"{base_url.rstrip('/')}/audio/transcriptions"
    target = urlsplit(endpoint)
    if (
        target.scheme != "http"
        or target.hostname not in ALLOWED_SPEECH_HOSTS
        or not target.path.endswith("/audio/transcriptions")
        or target.query
        or target.fragment
        or target.username is not None
    ):
        raise SpeechUnavailableError("Недопустимый адрес локального сервиса распознавания речи.")

    boundary, body = _encode_multipart(
        _clean_filename(filename),
        content_type or "audio/webm",
        payload,
        {"language": language},
    )
    connection = None
    try:
        connection = HTTPConnection(target.hostname, target.port, timeout=timeout)
        connection.request(
            "POST",
            target.path,
            body=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        response = connection.getresponse()
        raw = response.read(65536)
        parsed = json.loads(raw) if raw else {}
        if response.status != 200:
            detail = parsed.get("detail") if isinstance(parsed, dict) else None
            raise SpeechUnavailableError(
                detail or "Локальный сервис Whisper не смог распознать запись.",
                status=503 if response.status >= 500 else response.status,
            )
        text = (parsed.get("text") or "").strip() if isinstance(parsed, dict) else ""
        return {
            "text": text,
            "language": parsed.get("language", language) if isinstance(parsed, dict) else language,
            "duration": parsed.get("duration") if isinstance(parsed, dict) else None,
            "simulation": True,
        }
    except SpeechUnavailableError:
        raise
    except (OSError, ValueError, HTTPException) as exc:
        raise SpeechUnavailableError(
            "Сервис распознавания речи Whisper недоступен. Проверьте контейнер whisper и путь к модели."
        ) from exc
    finally:
        if connection is not None:
            connection.close()
