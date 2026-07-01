from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

from app.core.config import MaterialSource, get_settings
from app.models import Material
from app.schemas import FrameworkExtractRequest, VideoAnalyzeRequest, VideoAnalyzeResult, VideoReferenceOut
from app.services.framework_service import build_framework_markdown
from app.services.llm_service import extract_framework
from app.services.material_service import sync_materials


VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}


def _source_by_key_or_type(key: str, source_type: str) -> MaterialSource | None:
    settings = get_settings()
    for source in settings.material_sources:
        if source.key == key or source.source_type == source_type:
            return source
    return None


def _video_root() -> Path:
    source = _source_by_key_or_type("hot_copy_references", "hot_reference")
    if not source:
        raise RuntimeError("未配置爆款文案参考视频目录")
    source.path.mkdir(parents=True, exist_ok=True)
    return source.path


def _framework_root() -> Path:
    source = _source_by_key_or_type("frameworks", "framework")
    if not source:
        raise RuntimeError("未配置爆款文案框架目录")
    source.path.mkdir(parents=True, exist_ok=True)
    return source.path


def _transcript_root() -> Path:
    settings = get_settings()
    explicit = os.getenv("VIDEO_TRANSCRIPTS_PATH", "").strip()
    if explicit:
        root = Path(explicit)
        if not root.is_absolute():
            root = settings.project_root / root
    else:
        source = _source_by_key_or_type("obsidian_sources", "reference")
        root = (source.path if source else settings.obsidian_vault_path / "wiki" / "sources") / "video-transcripts"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _safe_stem(path: Path) -> str:
    stem = "".join("-" if char in '<>:"/\\|?*\x00' else char for char in path.stem).strip(" .-")
    return stem[:80] or "video-reference"


def _is_under(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _resolve_video_path(video_path: str) -> Path:
    root = _video_root()
    path = Path(video_path)
    if not path.is_absolute():
        path = root / path
    path = path.resolve()
    if not _is_under(path, root):
        raise ValueError("视频文件必须位于爆款文案参考目录内")
    if path.suffix.lower() not in VIDEO_EXTENSIONS:
        raise ValueError("只支持 mp4/mov/mkv/webm/avi/m4v 视频文件")
    if not path.exists():
        raise FileNotFoundError(f"视频文件不存在：{path}")
    return path


def _transcript_path(video_path: Path) -> Path:
    return _transcript_root() / f"{_safe_stem(video_path)}.transcript.md"


def _find_framework_path(video_path: Path) -> str:
    root = _framework_root()
    video_posix = video_path.resolve().as_posix()
    for path in sorted(root.rglob("*.md"), key=lambda item: item.stat().st_mtime, reverse=True):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")[:2000]
        except OSError:
            continue
        if video_posix in text:
            return path.resolve().as_posix()
    return ""


def _video_to_out(video_path: Path) -> VideoReferenceOut:
    transcript = _transcript_path(video_path)
    framework = _find_framework_path(video_path)
    if framework:
        status = "framework_created"
    elif transcript.exists():
        status = "transcribed"
    else:
        status = "pending"
    stat = video_path.stat()
    return VideoReferenceOut(
        name=video_path.name,
        path=video_path.resolve().as_posix(),
        size=stat.st_size,
        updated_at=datetime.fromtimestamp(stat.st_mtime),
        status=status,  # type: ignore[arg-type]
        transcript_path=transcript.resolve().as_posix() if transcript.exists() else "",
        framework_path=framework,
    )


def list_video_references() -> list[VideoReferenceOut]:
    root = _video_root()
    videos = [path for path in root.rglob("*") if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS]
    videos.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return [_video_to_out(path) for path in videos]


def _job_dir(video_path: Path) -> Path:
    digest = hashlib.sha1(video_path.resolve().as_posix().encode("utf-8")).hexdigest()[:16]
    root = get_settings().local_data_dir / "video_jobs" / digest
    root.mkdir(parents=True, exist_ok=True)
    return root


def _extract_audio(video_path: Path) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("未找到 ffmpeg。请先安装 ffmpeg，或把 ffmpeg 加入系统 PATH 后再分析视频。")

    audio_path = _job_dir(video_path) / "audio.wav"
    command = [
        ffmpeg,
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        str(audio_path),
    ]
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()[-500:]
        raise RuntimeError(f"视频音频提取失败：{detail}")
    return audio_path


async def _transcribe_with_api(audio_path: Path) -> str:
    settings = get_settings()
    if not settings.openai_configured:
        raise RuntimeError("未配置 OpenAI 兼容 API，无法使用云端音频转写。")

    model = os.getenv("OPENAI_TRANSCRIBE_MODEL", "whisper-1")
    url = f"{settings.openai_base_url}/audio/transcriptions"
    headers = {"Authorization": f"Bearer {settings.openai_api_key}"}
    with audio_path.open("rb") as audio_file:
        files = {"file": (audio_path.name, audio_file, "audio/wav")}
        data = {"model": model, "response_format": "json"}
        async with httpx.AsyncClient(timeout=300) as client:
            response = await client.post(url, headers=headers, data=data, files=files)
            response.raise_for_status()
            payload = response.json()
    text = str(payload.get("text") or "").strip()
    if not text:
        raise RuntimeError("音频转写接口没有返回 text 字段。")
    return text


def _transcribe_with_local_whisper(audio_path: Path) -> str:
    try:
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("本机未安装 faster-whisper，无法使用本地 Whisper 转写。") from exc

    model_name = os.getenv("LOCAL_WHISPER_MODEL", "base")
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(audio_path), language="zh", vad_filter=True)
    text = "\n".join(segment.text.strip() for segment in segments if segment.text.strip()).strip()
    if not text:
        raise RuntimeError("本地 Whisper 没有识别出文字。")
    return text


async def _transcribe_audio(audio_path: Path) -> tuple[str, str]:
    errors: list[str] = []
    try:
        return await _transcribe_with_api(audio_path), os.getenv("OPENAI_TRANSCRIBE_MODEL", "whisper-1")
    except Exception as exc:
        errors.append(f"API 转写失败：{exc}")

    try:
        return _transcribe_with_local_whisper(audio_path), f"faster-whisper/{os.getenv('LOCAL_WHISPER_MODEL', 'base')}"
    except Exception as exc:
        errors.append(f"本地 Whisper 转写失败：{exc}")

    raise RuntimeError("视频已抽取音频，但转写失败。\n" + "\n".join(errors))


def _write_transcript(video_path: Path, transcript: str, engine: str) -> Path:
    path = _transcript_path(video_path)
    now = datetime.utcnow().isoformat(timespec="seconds")
    markdown = "\n".join(
        [
            "---",
            f"title: {_safe_stem(video_path)} 视频转写稿",
            "category: 视频转写稿",
            f"source_video: {video_path.resolve().as_posix()}",
            f"transcription_engine: {engine}",
            f"created: {now}",
            "tags: [视频转写, 爆款文案参考]",
            "---",
            "",
            f"# {_safe_stem(video_path)} 视频转写稿",
            "",
            "## 原始口播文案",
            "",
            transcript.strip(),
            "",
        ]
    )
    path.write_text(markdown, encoding="utf-8")
    return path


def _material_from_transcript(video_path: Path, transcript_path: Path, transcript: str) -> Material:
    now = datetime.utcnow()
    title = f"{_safe_stem(video_path)} 视频转写稿"
    summary = transcript.strip().replace("\n", " ")[:180]
    return Material(
        id=0,
        path=transcript_path.resolve().as_posix(),
        source_key="video_transcripts",
        source_label="视频转写稿",
        source_type="reference",
        source_priority=95,
        title=title,
        category="视频转写稿",
        tags=json.dumps(["视频转写", "爆款文案参考"], ensure_ascii=False),
        summary=summary,
        content=transcript,
        content_hash=hashlib.sha256(transcript.encode("utf-8")).hexdigest(),
        mtime=transcript_path.stat().st_mtime if transcript_path.exists() else 0,
        created_at=now,
        updated_at=now,
    )


def _append_video_source(markdown: str, video_path: Path, transcript_path: Path) -> str:
    lines = markdown.splitlines()
    if lines and lines[0] == "---":
        for index in range(1, len(lines)):
            if lines[index] == "---":
                lines.insert(index, f"source_transcript: {transcript_path.resolve().as_posix()}")
                lines.insert(index, f"source_video: {video_path.resolve().as_posix()}")
                break
    lines.extend(
        [
            "",
            "## 原始视频",
            "",
            f"- 视频文件：{video_path.resolve().as_posix()}",
            f"- 转写稿：{transcript_path.resolve().as_posix()}",
            "",
        ]
    )
    return "\n".join(lines)


async def analyze_video_reference(db: Session, payload: VideoAnalyzeRequest) -> VideoAnalyzeResult:
    video_path = _resolve_video_path(payload.video_path)
    transcript_path = _transcript_path(video_path)
    transcript_text = ""
    engine = "existing-transcript"

    if transcript_path.exists():
        raw = transcript_path.read_text(encoding="utf-8", errors="ignore")
        transcript_text = raw.split("## 原始口播文案", 1)[-1].strip() or raw
    else:
        audio_path = _extract_audio(video_path)
        transcript_text, engine = await _transcribe_audio(audio_path)
        transcript_path = _write_transcript(video_path, transcript_text, engine)

    topic = f"{_safe_stem(video_path)} 视频文案框架"
    if payload.topic.strip():
        topic = f"{topic}（参考选题：{payload.topic.strip()[:40]}）"
    request = FrameworkExtractRequest(
        platform=payload.platform,
        topic=topic,
        material_ids=[],
        seed=payload.seed or "请从原始视频口播中深入拆解可复用的爆款文案框架。",
        save_to_library=False,
        use_reference_library=False,
    )
    material = _material_from_transcript(video_path, transcript_path, transcript_text)
    extracted = await extract_framework(request, [material])
    created_at = datetime.utcnow()
    markdown = _append_video_source(build_framework_markdown(request, extracted, [material], created_at), video_path, transcript_path)

    framework_root = _framework_root()
    framework_path = framework_root / f"{_safe_stem(video_path)}-视频拆解框架.md"
    if framework_path.exists():
        framework_path = framework_root / f"{_safe_stem(video_path)}-视频拆解框架-{created_at:%Y%m%d%H%M%S}.md"
    framework_path.write_text(markdown, encoding="utf-8")
    sync_materials(db)

    from app.schemas import FrameworkExtractResult, FrameworkStep
    from app.services.material_service import material_to_out

    framework = FrameworkExtractResult(
        title=str(extracted["title"]),
        summary=str(extracted["summary"]),
        opening_hooks=[str(item) for item in extracted["opening_hooks"]],  # type: ignore[index]
        structure_steps=[FrameworkStep(**step) for step in extracted["structure_steps"]],  # type: ignore[index,arg-type]
        reusable_rules=[str(item) for item in extracted["reusable_rules"]],  # type: ignore[index]
        tags=[str(item) for item in extracted["tags"]],  # type: ignore[index]
        markdown=markdown,
        model=str(extracted["model"]),
        source=str(extracted["source"]),  # type: ignore[arg-type]
        saved_path=framework_path.resolve().as_posix(),
        material_count=1,
        materials=[material_to_out(material)],
        created_at=created_at,
    )
    return VideoAnalyzeResult(
        video=_video_to_out(video_path),
        transcript_path=transcript_path.resolve().as_posix(),
        framework=framework,
    )
