"""
BUDDY AI 2.0 — FastAPI REST Router & Hardware Gateway

Architecture & Endpoints Overview:
  - System Telemetry & Configuration:
      - /api/health: Aggregated operational status of Ollama, Whisper STT, Fish Audio/Edge-TTS, and SQLite DB.
      - /api/config: Public runtime parameters including active model tier, fallback flags, and language codes.
  - Conversational Agent & Grounding:
      - /api/chat: Central multi-turn dialog pipeline dispatching to Agent Orchestrator with RAG citations,
        hardware LED state triggers ("THINKING"), and background TTS audio streaming to ESP32 speaker.
  - Speech Services (STT & TTS):
      - /api/voice/transcribe: Audio file upload pipeline powering Whisper speech-to-text.
      - /api/voice/record-esp32: On-demand I2S audio capture from ESP32 INMP441 microphone over Wi-Fi.
      - /api/voice/speak: Text-to-speech synthesis generating WAV/MP3 files and optional robot playback.
      - /api/voice/audio/{filename}: Static audio streaming endpoint for synthesized WAV/MP3 files.
  - College Knowledge & Directory:
      - /api/college/departments, /events, /announcements, /hours, /faqs: Direct SQLite repository queries.
  - Document Ingestion & Hybrid Retrieval:
      - /api/documents/upload: Universal multi-format document parser with lifecycle review workflow.
      - /api/documents/list & /search: Hybrid FTS5 BM25 full-text + dense vector semantic search.
  - Admin Governance & Diagnostics:
      - /api/admin/login: JWT token issuance for administrative routes.
      - /api/admin/knowledge/pending, /approve, /reject: Staging lifecycle approval workflow.
      - /api/admin/indexes/rebuild: Triggers simultaneous FTS5 and vector index rebuilds.
      - /api/admin/diagnostics: Multi-provider latency and database integrity audit.
  - Hardware Control & Audio Actuation:
      - /api/hardware/led-state & /led-status: Direct RGB LED color/animation orchestration on ESP32-S3.
      - /api/hardware/display: ST7789 TFT screen text/status updates.
      - /api/hardware/chime: Auditory chime tone test on MAX98357A I2S amplifier.
      - /api/hardware/stop-voice: Immediate audio cutoff and LED sync.
"""

import shutil
import uuid
from pathlib import Path
from typing import Dict, Any, List, Optional
from fastapi import APIRouter, UploadFile, File, Form, Depends, HTTPException, status, BackgroundTasks
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..config import settings, UPLOAD_DIR
from ..database.repository import repo
from ..database.models import (
    FAQModel, DepartmentModel, RoomModel, FacultyModel,
    EventModel, AnnouncementModel, CitationModel
)
from ..documents.ingestion import ingest_text_file, ingest_pdf_file, ingest_universal_file
from ..documents.vector_store import vector_store
from ..documents.hybrid_retrieval import hybrid_search, build_citations
from ..services.unified_provider import provider_manager
from ..security.file_validation import sanitize_filename
from ..services.ollama_service import check_ollama_status
from ..agent.orchestrator import orchestrator
from ..voice.transcription import transcribe_audio_file, is_whisper_installed
from ..voice.synthesis import synthesize_speech, is_fish_tts_server_alive
from ..voice.audio_utils import AUDIO_DIR
from ..security.authentication import authenticate_admin, verify_admin_token
from ..hardware.rgb_controller import rgb_controller
from ..hardware.esp32_client import esp32_client

router = APIRouter(prefix="/api")


# --- Request / Response Models ---
class ChatRequest(BaseModel):
    """Schema for incoming user chat messages and target audio playback device dispatch."""
    message: str
    session_id: Optional[str] = None
    audio_output_target: Optional[str] = "both"


class ChatResponse(BaseModel):
    """Schema for agent responses including grounded citations, simulation flags, and TTS metadata."""
    response: str
    session_id: str
    citations: List[CitationModel]
    is_simulated: bool
    tts: Optional[Dict[str, Any]] = None


class SpeakRequest(BaseModel):
    """Schema for standalone text-to-speech synthesis requests."""
    text: str


class LedStateRequest(BaseModel):
    """Schema for setting ESP32-S3 RGB LED animations and spectral audio amplitudes."""
    state: str
    amplitude: Optional[float] = 0.0
    bass: Optional[float] = None
    mid: Optional[float] = None
    treble: Optional[float] = None


class DisplayMessageRequest(BaseModel):
    """Schema for pushing notification headers and bodies to the ST7789 TFT display."""
    title: str
    body: str


class AdminLoginRequest(BaseModel):
    """Schema for administrative credential authentication."""
    username: str
    password: str


# --- Health & Config Endpoints ---
@router.get("/health")
async def health_check():
    """
    Performs an aggregated system health audit across Ollama LLM, Faster-Whisper STT,
    Fish Audio / Edge-TTS synthesis engines, SQLite database, and indexed documents.
    """
    ollama_stat = await check_ollama_status()
    whisper_ready = is_whisper_installed()
    docs = repo.list_documents()
    
    return {
        "status": "online",
        "service": "BUDDY Reception Agent",
        "database": "connected",
        "ollama": ollama_stat,
        "whisper": {
            "installed": whisper_ready,
            "model": settings.STT_MODEL,
            "device": settings.STT_DEVICE
        },
        "tts": {
            "enabled": settings.TTS_ENABLED,
            "engine": "Fish Audio S2 Pro (Q5_K_M GGUF)",
            "server_active": is_fish_tts_server_alive()
        },
        "documents_indexed": len(docs),
        "web_search_enabled": settings.WEB_SEARCH_ENABLED
    }


@router.get("/config")
def get_public_config():
    """Returns public runtime configurations for frontend initialization and client feature flags."""
    return {
        "model_name": settings.OLLAMA_MODEL,
        "stt_language": settings.STT_LANGUAGE,
        "stt_model": settings.STT_MODEL,
        "tts_enabled": settings.TTS_ENABLED,
        "web_search_enabled": settings.WEB_SEARCH_ENABLED,
        "mock_fallback_active": settings.MOCK_AI_FALLBACK
    }


def _stream_audio_to_esp32_bg(audio_path_str: str):
    """
    Background worker that decodes and streams TTS audio files to the ESP32 MAX98357A I2S amplifier over Wi-Fi.
    """
    try:
        p = Path(audio_path_str)
        if p.exists():
            data = p.read_bytes()
            esp32_client.stream_wav_to_speaker(data)
    except Exception as e:
        print(f"[ESP32 Speaker Stream] Error: {e}")


# --- Chat Endpoint ---
@router.post("/chat", response_model=ChatResponse)
async def chat_endpoint(req: ChatRequest, background_tasks: BackgroundTasks):
    """
    Main conversational endpoint:
    1. Sets hardware RGB LED state to 'THINKING'.
    2. Dispatches query to Agent Orchestrator (fast-path heuristics, hybrid RAG, multi-turn LLM).
    3. Triggers voice synthesis and schedules asynchronous streaming to ESP32 MAX98357A speaker if requested.
    4. Returns grounded response with structured citations and playback metadata.
    """
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    # Notify hardware LED that reasoning/search has started
    rgb_controller.set_state("THINKING")

    result = await orchestrator.run(
        user_message=req.message,
        session_id=req.session_id
    )

    tts_meta: Dict[str, Any] = {
        "enabled": settings.TTS_ENABLED,
        "engine": getattr(settings, "TTS_ENGINE", "edge_tts"),
        "audio_url": None
    }
    if settings.TTS_ENABLED and not getattr(settings, "TTS_ASYNC_RESPONSE", False):
        try:
            synth = synthesize_speech(result["response"])
            if synth.get("enabled") and synth.get("audio_url"):
                tts_meta["audio_url"] = synth.get("audio_url")
                # Only stream to physical ESP32 speaker if requested
                target = (req.audio_output_target or "both").lower()
                if target in ("robot", "both") and synth.get("file_path"):
                    background_tasks.add_task(_stream_audio_to_esp32_bg, synth["file_path"])
        except Exception as e:
            print(f"[Chat] Pre-synthesis error: {e}")

    return ChatResponse(
        response=result["response"],
        session_id=result["session_id"],
        citations=result["citations"],
        is_simulated=result["is_simulated"],
        tts=tts_meta
    )


# --- Voice Endpoints ---
@router.post("/voice/transcribe")
async def transcribe_voice(audio: UploadFile = File(...)):
    """
    Accepts an uploaded client audio recording, persists to temporary storage, and transcribes
    using Faster-Whisper with automatic multilingual language detection (English/Hindi/Marathi).
    """
    if not audio:
        raise HTTPException(status_code=400, detail="No audio file received.")

    # Notify hardware LED that audio transcription has started
    rgb_controller.set_state("THINKING")

    suffix = Path(audio.filename or "recording.wav").suffix or ".wav"
    temp_path = AUDIO_DIR / f"rec_{uuid.uuid4().hex[:8]}{suffix}"

    with open(temp_path, "wb") as buffer:
        shutil.copyfileobj(audio.file, buffer)

    try:
        res = transcribe_audio_file(temp_path)
        return res
    finally:
        # Clean up temp upload file
        if temp_path.exists():
            try:
                temp_path.unlink()
            except Exception:
                pass


@router.post("/voice/record-esp32")
async def record_esp32_mic(seconds: int = 4):
    """
    Triggers an on-demand audio capture from the ESP32 INMP441 microphone over Wi-Fi,
    persists the 16kHz WAV file, and runs Faster-Whisper GPU speech recognition.
    """
    if seconds < 1:
        seconds = 1
    if seconds > 10:
        seconds = 10

    # Notify hardware LED that listening has started
    rgb_controller.set_state("LISTENING")

    wav_bytes = esp32_client.fetch_mic_recording(seconds=seconds)
    if not wav_bytes or len(wav_bytes) <= 44:
        rgb_controller.set_state("IDLE")
        return {"success": False, "text": "", "error": "No audio received from ESP32 INMP441 microphone. Please ensure the board is online."}

    # Notify hardware LED that reasoning/transcription has started
    rgb_controller.set_state("THINKING")

    temp_path = AUDIO_DIR / f"esp32_mic_{uuid.uuid4().hex[:8]}.wav"
    try:
        temp_path.write_bytes(wav_bytes)
        res = transcribe_audio_file(temp_path)
        return res
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except Exception:
                pass


@router.post("/voice/speak")
def speak_endpoint(req: SpeakRequest, background_tasks: BackgroundTasks):
    """
    Synthesizes input text into speech and enqueues audio streaming to the ESP32 speaker.
    """
    res = synthesize_speech(req.text)
    if res.get("enabled") and res.get("file_path"):
        background_tasks.add_task(_stream_audio_to_esp32_bg, res["file_path"])
    return res


@router.post("/hardware/stream-audio")
def stream_audio_to_speaker(audio_url: str, background_tasks: BackgroundTasks):
    """Streams an existing audio URL file directly to the ESP32 MAX98357A speaker in background."""
    filename = Path(audio_url).name
    target = AUDIO_DIR / filename
    if not target.exists():
        raise HTTPException(status_code=404, detail="Audio file not found")
    background_tasks.add_task(_stream_audio_to_esp32_bg, str(target))
    return {"ok": True, "message": f"Streaming {filename} to ESP32 speaker"}


@router.get("/voice/audio/{filename}")
@router.head("/voice/audio/{filename}")
def serve_audio(filename: str):
    """Serves synthesized WAV or MP3 audio files directly to clients or hardware players."""
    file_path = AUDIO_DIR / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Audio file not found.")
    media_type = "audio/mpeg" if file_path.suffix.lower() == ".mp3" else "audio/wav"
    return FileResponse(file_path, media_type=media_type)


# --- College Information Endpoints ---
@router.get("/college/departments")
def get_departments():
    """Returns the complete directory of academic and administrative college departments."""
    return repo.list_departments()


@router.get("/college/events")
def get_events():
    """Returns the verified calendar of upcoming college seminars, workshops, and festivals."""
    return repo.get_upcoming_events()


@router.get("/college/announcements")
def get_announcements():
    """Returns the latest active administrative and academic announcements."""
    return repo.get_announcements()


@router.get("/college/hours")
def get_hours():
    """Returns operating schedules for campus departments, libraries, and administrative offices."""
    return repo.get_college_hours()


@router.get("/college/faqs")
def get_faqs():
    """Returns curated frequently asked questions regarding admissions, academics, and facilities."""
    return repo.list_faqs()


# --- Document Upload & Retrieval ---
@router.post("/documents/upload")
async def upload_document(
    file: UploadFile = File(...),
    auto_approve: bool = False,
    authenticated: bool = Depends(verify_admin_token)
):
    """
    Uploads and ingests universal multi-format college documents (PDF, DOCX, TXT, CSV, JSON):
    - Validates file extensions and prevents directory traversal attacks.
    - Generates semantic overlapping chunks and extracts calendar events automatically.
    - Routes content to pending admin review or immediately activates indexing if auto_approve is True.
    """
    safe_name = sanitize_filename(file.filename or "document.txt")
    dest_path = UPLOAD_DIR / safe_name
    with open(dest_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    res = ingest_universal_file(dest_path, auto_approve=auto_approve)
    doc_id = res.get("document_id")
    raw_doc = repo.get_document_by_id(doc_id) if doc_id else repo.get_document_by_name(safe_name)

    chunk_count = res.get("chunk_count", 0)
    meta = {
        "id": doc_id,
        "filename": safe_name,
        "title": safe_name.replace("_", " ").rsplit(".", 1)[0],
        "total_pages": raw_doc["total_pages"] if raw_doc else 1,
        "uploaded_at": raw_doc["uploaded_at"] if raw_doc else "just now",
        "chunk_count": chunk_count,
        "status": res.get("lifecycle_status", "pending_review")
    }

    return {
        "status": res.get("status", "success"),
        "metadata": meta,
        "chunk_count": chunk_count,
        "lifecycle_status": res.get("lifecycle_status"),
        "version": res.get("version", 1),
        "event_extracted": res.get("event_extracted"),
        "diff_summary": res.get("diff_summary"),
        "pending_update_id": res.get("pending_update_id"),
        "warnings": res.get("warnings", [])
    }


@router.get("/documents/list")
def list_documents():
    """Lists all uploaded and ingested knowledge documents in the repository."""
    return repo.list_documents()


@router.get("/documents/search")
def search_documents_endpoint(query: str, top_k: int = 5):
    """
    Performs hybrid retrieval combining FTS5 BM25 keyword matching with dense vector dot-product scoring,
    and returns citations formatted for LLM attribution.
    """
    results = hybrid_search(query, top_k=top_k)
    citations = build_citations(results)
    return {
        "query": query,
        "count": len(results),
        "results": results,
        "citations": citations
    }


# --- Admin Authentication & Management ---
@router.post("/admin/login")
def admin_login(req: AdminLoginRequest):
    """Authenticates administrative credentials and returns a secure JWT bearer token."""
    token = authenticate_admin(req.username, req.password)
    return {"status": "authenticated", "token": token}


# --- Admin Knowledge Approval & Lifecycle Endpoints ---
@router.get("/admin/knowledge/pending")
def list_pending_knowledge_updates(auth: bool = Depends(verify_admin_token)):
    """Lists all unapproved document ingestion diffs awaiting admin verification."""
    return repo.list_pending_updates(status="pending")


@router.post("/admin/knowledge/approve/{update_id}")
def approve_knowledge_update(update_id: int, auth: bool = Depends(verify_admin_token)):
    """Approves a staged document diff and incorporates it into the active knowledge base."""
    success = repo.approve_pending_update(update_id, reviewer="admin")
    if not success:
        raise HTTPException(status_code=404, detail="Pending update not found or already processed.")
    return {"status": "approved", "update_id": update_id}


@router.post("/admin/knowledge/reject/{update_id}")
def reject_knowledge_update(update_id: int, auth: bool = Depends(verify_admin_token)):
    """Rejects a staged document diff and marks it rejected without modifying active indexes."""
    success = repo.reject_pending_update(update_id, reviewer="admin")
    if not success:
        raise HTTPException(status_code=404, detail="Pending update not found.")
    return {"status": "rejected", "update_id": update_id}


@router.get("/admin/knowledge/versions")
def list_document_versions_endpoint(document_id: Optional[int] = None, auth: bool = Depends(verify_admin_token)):
    """Retrieves version history and audit logs for tracked documents."""
    return repo.list_document_versions(document_id=document_id)


@router.post("/admin/indexes/rebuild")
def rebuild_indexes_endpoint(auth: bool = Depends(verify_admin_token)):
    """Forces a complete rebuild of both FTS5 full-text and semantic vector stores from approved chunks."""
    res = vector_store.rebuild_all_indexes()
    return res


@router.get("/admin/diagnostics")
async def get_system_diagnostics(auth: bool = Depends(verify_admin_token)):
    """Gathers end-to-end latency, health stats across LLM providers, and vector indexing audit reports."""
    health = await provider_manager.get_all_health()
    pending = repo.list_pending_updates()
    docs = repo.list_documents()
    return {
        "providers": health,
        "total_documents": len(docs),
        "pending_reviews": len(pending),
        "vector_indexing_errors": vector_store.indexing_errors
    }


@router.post("/admin/faq")
def add_faq(faq: FAQModel, auth: bool = Depends(verify_admin_token)):
    """Creates or updates a curated FAQ item in the database."""
    faq_id = repo.add_faq(faq)
    return {"status": "created", "id": faq_id}


@router.post("/admin/department")
def add_department(dept: DepartmentModel, auth: bool = Depends(verify_admin_token)):
    """Adds or updates an academic department record."""
    dept_id = repo.add_department(dept)
    return {"status": "saved", "id": dept_id}


@router.post("/admin/room")
def add_room(room: RoomModel, auth: bool = Depends(verify_admin_token)):
    """Adds or updates a campus room or laboratory mapping record."""
    room_id = repo.add_room(room)
    return {"status": "saved", "id": room_id}


@router.post("/admin/faculty")
def add_faculty(fac: FacultyModel, auth: bool = Depends(verify_admin_token)):
    """Adds or updates a faculty profile record."""
    fac_id = repo.add_faculty(fac)
    return {"status": "saved", "id": fac_id}


@router.post("/admin/event")
def add_event(event: EventModel, auth: bool = Depends(verify_admin_token)):
    """Publishes a verified calendar event to the database."""
    event_id = repo.add_event(event)
    return {"status": "saved", "id": event_id}


@router.post("/admin/announcement")
def add_announcement(ann: AnnouncementModel, auth: bool = Depends(verify_admin_token)):
    """Broadcasts a campus-wide administrative announcement."""
    ann_id = repo.add_announcement(ann)
    return {"status": "saved", "id": ann_id}


# --- Hardware RGB LED Endpoints ---
@router.post("/hardware/led-state")
def set_hardware_led(req: LedStateRequest):
    """Updates the ESP32-S3 onboard RGB LED state over local Wi-Fi with audio frequency amplitude metadata."""
    success = rgb_controller.set_state(
        req.state,
        req.amplitude or 0.0,
        req.bass,
        req.mid,
        req.treble
    )
    return {"ok": success, "state": req.state}


@router.get("/hardware/led-status")
def get_hardware_led_status():
    """Returns local controller status and Wi-Fi connection health to the ESP32."""
    return rgb_controller.get_status()


@router.post("/hardware/led-ping")
def ping_hardware_led():
    """Actively pings the ESP32-S3 microcontroller to verify network connectivity."""
    return rgb_controller.test_connection()


@router.post("/hardware/display")
def update_hardware_display(req: DisplayMessageRequest):
    """Sends a title and message to the ST7789 TFT display on the ESP32."""
    success = esp32_client.update_display(req.title, req.body)
    return {"ok": success}


@router.post("/hardware/chime")
def trigger_hardware_chime():
    """Triggers the MAX98357A speaker chime tone test."""
    success = esp32_client.trigger_chime()
    return {"ok": success}


@router.get("/hardware/esp32-health")
def get_esp32_health():
    """Queries the ESP32-S3 microcontroller directly over local Wi-Fi."""
    return esp32_client.check_health()


@router.post("/hardware/stop-voice")
def stop_hardware_voice(target_state: str = "IDLE", reset_state: Any = True):
    """Immediately halts audio playback on ESP32 speaker and synchronizes display & LED."""
    target = target_state.strip().upper() if target_state else "IDLE"
    if target not in ("IDLE", "LISTENING", "THINKING", "SPEAKING", "HAPPY", "ERROR"):
        target = "IDLE"

    rgb_controller.set_state(target)
    esp_res = esp32_client.stop_speaker(target_state=target)
    return {"ok": True, "state": target, "esp32_stopped": esp_res}


@router.get("/hardware/led-states")
def get_hardware_led_states():
    """Returns the list of valid RGB visual state identifiers."""
    return {"states": rgb_controller.get_valid_states()}


@router.get("/system/stats")
def get_system_runtime_stats():
    """
    Returns aggregated runtime statistics across the relational database,
    dense vector store, and conversational session manager.
    """
    return {
        "database": repo.get_database_stats(),
        "vector_store": vector_store.get_stats(),
        "orchestrator": orchestrator.get_status()
    }


@router.get("/health/ping")
def ping_endpoint():
    """Lightweight API liveness probe returning immediate operational readiness."""
    return {"status": "ok", "service": "buddy-api"}

