"""Offline local Faster-Whisper transcription server for the demo."""

from contextlib import asynccontextmanager
import os
from pathlib import Path
import tempfile
import threading

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from faster_whisper import WhisperModel


DEFAULT_PROMPT = (
    "Платёжное поручение, УНП, БИК, BYN, белорусских рублей, "
    "ООО Альфа, ООО Бета, ООО Гамма, СберБизнес, назначение платежа, "
    "прогноз, остаток по счёту."
)


def _model_ready(model_path: str) -> bool:
    path = Path(model_path)
    return path.is_dir() and (path / "model.bin").is_file() and (path / "config.json").is_file()


def create_whisper_app() -> FastAPI:
    model_path = os.environ.get("WHISPER_MODEL_PATH", "/whisper-models/large-v3-turbo").strip()
    device = os.environ.get("WHISPER_DEVICE", "cpu").strip() or "cpu"
    compute_type = os.environ.get("WHISPER_COMPUTE_TYPE", "int8").strip() or "int8"
    default_language = os.environ.get("WHISPER_LANGUAGE", "ru").strip() or "ru"
    default_beam = max(1, int(os.environ.get("WHISPER_BEAM_SIZE", "5")))
    default_vad = os.environ.get("WHISPER_VAD_FILTER", "1").strip() not in {"0", "false", "False", "no"}
    default_prompt = os.environ.get("WHISPER_INITIAL_PROMPT", DEFAULT_PROMPT).strip() or None
    cpu_threads = int(os.environ.get("WHISPER_CPU_THREADS", "0"))

    lock = threading.Lock()
    state: dict[str, WhisperModel | None] = {"model": None}

    def get_model() -> WhisperModel:
        with lock:
            if state["model"] is not None:
                return state["model"]
            if not _model_ready(model_path):
                raise HTTPException(
                    503,
                    f"Модель Whisper не найдена по пути {model_path}. Скачайте её локально и перезапустите запрос.",
                )
            state["model"] = WhisperModel(
                model_path,
                device=device,
                compute_type=compute_type,
                cpu_threads=cpu_threads,
                local_files_only=True,
            )
            return state["model"]

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if _model_ready(model_path):
            get_model()
        yield

    app = FastAPI(title="Local Whisper STT", lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.get("/health")
    def health():
        return {
            "status": "ok" if _model_ready(model_path) else "missing_model",
            "model_path": model_path,
            "loaded": state["model"] is not None,
        }

    @app.post("/v1/audio/transcriptions")
    async def transcribe(
        file: UploadFile = File(...),
        language: str | None = Form(default=None),
        prompt: str | None = Form(default=None),
    ):
        payload = await file.read()
        if not payload:
            raise HTTPException(422, "Аудиофайл пустой")
        if len(payload) > 25 * 1024 * 1024:
            raise HTTPException(413, "Аудиофайл превышает 25 МБ")
        model = get_model()
        suffix = Path(file.filename or "audio.webm").suffix[:10] or ".webm"
        with tempfile.NamedTemporaryFile(suffix=suffix) as temp:
            temp.write(payload)
            temp.flush()
            with lock:
                segments, info = model.transcribe(
                    temp.name,
                    language=(language or default_language) or None,
                    beam_size=default_beam,
                    vad_filter=default_vad,
                    vad_parameters={"min_silence_duration_ms": 300} if default_vad else None,
                    initial_prompt=prompt if prompt is not None else default_prompt,
                    condition_on_previous_text=True,
                    temperature=0.0,
                )
                text = " ".join(segment.text.strip() for segment in segments if segment.text.strip()).strip()
        return {
            "text": text,
            "language": info.language,
            "duration": round(float(info.duration), 2),
        }

    return app
