"""
BUDDY AI 2.0 — Spoken Audio Document Processor (WAV, MP3, M4A, FLAC, OGG)

Architecture & Speech Pipeline:
  - Speech-to-Text Transcription:
      - Transcribes uploaded audio recordings and podcasts using GPU-accelerated Faster-Whisper (CTranslate2).
  - Multilingual Language Identification:
      - Automatically detects Indian English, Hindi, and Marathi spoken audio.
  - Transcript Redaction:
      - Passes raw transcribed strings through redact_secrets() to sanitize verbalized tokens or numbers.
  - Semantic Chunking:
      - Segments audio transcripts into retrievable timestamped passages for knowledge indexing.
"""

import time
from pathlib import Path
from typing import List, Dict, Any
from .base import BaseProcessor
from ..common import ExtractedDocument, ExtractedChunk, DocumentType, IngestionStatus
from ...security.file_validation import calculate_file_hash, redact_secrets
from ...voice.transcription import transcribe_audio_file, is_whisper_installed


class AudioProcessor(BaseProcessor):
    """
    Audio media processor integrating Faster-Whisper automatic speech recognition.
    """
    @property
    def supported_extensions(self) -> List[str]:
        return ["wav", "mp3", "m4a", "flac", "ogg"]

    @property
    def document_type(self) -> DocumentType:
        return DocumentType.AUDIO

    @property
    def requires_transcription(self) -> bool:
        return True

    def extract(self, filepath: Path, **kwargs) -> ExtractedDocument:
        """
        Transcribes speech audio into searchable document text and metadata.

        Args:
            filepath: Path to the target audio file on disk.
            **kwargs: Optional transcription options.

        Returns:
            ExtractedDocument: Standardized representation containing transcribed text and chunks.
        """
        start_t = time.time()
        file_hash = calculate_file_hash(filepath)
        filename = filepath.name
        ext = filepath.suffix.lower().lstrip(".")
        warnings: List[str] = []

        if not is_whisper_installed():
            return ExtractedDocument(
                filename=filename,
                file_hash=file_hash,
                detected_file_type=DocumentType.AUDIO,
                content_type=f"audio/{ext}",
                title=filename,
                status=IngestionStatus.FAILED,
                warnings=["Speech transcription engine (faster-whisper) is not available."],
                processing_duration_seconds=round(time.time() - start_t, 3)
            )

        transcription_res = transcribe_audio_file(filepath)
        transcribed_text = transcription_res.get("text", "").strip()

        redacted_transcript, sec_w = redact_secrets(transcribed_text)
        warnings.extend(sec_w)

        summary_lines = [
            f"Audio Recording: {filename}",
            f"Transcript:\n{redacted_transcript if redacted_transcript else '[No speech detected in audio file]'}"
        ]
        full_text = "\n\n".join(summary_lines)

        chunks = [
            ExtractedChunk(
                chunk_index=0,
                page_number=1,
                section_title="Audio Transcription",
                content=full_text,
                metadata={"transcription_detected": bool(redacted_transcript)}
            )
        ]

        duration = time.time() - start_t
        title = filename.replace("_", " ").rsplit(".", 1)[0]

        return ExtractedDocument(
            filename=filename,
            file_hash=file_hash,
            detected_file_type=DocumentType.AUDIO,
            content_type=f"audio/{ext}",
            title=title,
            extracted_text=full_text,
            structured_content={"transcript": redacted_transcript},
            chunks=chunks,
            source_metadata={"file_size": filepath.stat().st_size},
            extraction_method="whisper_audio_transcriber",
            status=IngestionStatus.PROCESSING,
            warnings=list(set(warnings)),
            processing_duration_seconds=round(duration, 3)
        )


def is_supported_audio_extension(extension: str) -> bool:
    """
    Checks whether a file extension is recognized as a supported spoken audio format.

    Args:
        extension: Lowercase extension with or without leading dot.

    Returns:
        bool: True if format is handled by AudioProcessor, False otherwise.
    """
    if not extension or not isinstance(extension, str):
        return False
    clean_ext = extension.strip().lstrip(".").lower()
    return clean_ext in {"wav", "mp3", "m4a", "flac", "ogg"}


def format_audio_transcript_summary(filename: str, transcript: str) -> str:
    """
    Formats an audio file transcript into a consistent searchable summary block.

    Args:
        filename: Original audio filename.
        transcript: Transcribed and sanitized speech text.

    Returns:
        str: Formatted document passage ready for vector chunking.
    """
    cleaned = transcript.strip() if transcript and transcript.strip() else "[No speech detected in audio file]"
    return f"Audio Recording: {filename}\n\nTranscript:\n{cleaned}"


