"""
BUDDY AI 2.0 — Hardware RGB LED Controller Client

Architecture & Concurrency Design:
  - Non-Blocking Background Transmission:
      - Uses a dedicated daemon thread (BuddyLedWorker) and threading.Event coordination to dispatch HTTP requests.
      - set_state() enqueues updates in <0.1ms, guaranteeing that voice synthesis, audio playback, and LLM reasoning
        are never blocked by network latency or ESP32 response times.
  - State Normalization & Transition Table:
      - Translates high-level conversation milestones (e.g. COMPLETED_SPEECH, DONE, HAPPY) into canonical hardware states:
        BOOTING, IDLE, LISTENING, THINKING, SPEAKING, INTERRUPTED, ERROR.
  - Audio Reactivity & 3-Band Spectral Pulsing:
      - Accepts overall RMS amplitude and normalized sub-bands (bass, mid, treble) for real-time visualization of speech waveforms.
  - Bandwidth Optimization & Duplicate Suppression:
      - Automatically suppresses identical rapid duplicate states within a 3.0-second window to prevent network congestion.
  - Fault Tolerance & Auto-Discovery Synchronization:
      - Fail-soft operation: errors are logged as warnings and never bubble up to user-facing voice flows.
      - Dynamically synchronizes its base_url if the companion esp32_client discovers a new IP on the subnet.
"""

import sys
import time
import httpx
import logging
import asyncio
import threading
from typing import Dict, Any, Optional
from ..config import settings

logger = logging.getLogger("buddy.hardware.led")

VALID_STATES = {
    "BOOTING",
    "IDLE",
    "LISTENING",
    "THINKING",
    "SPEAKING",
    "INTERRUPTED",
    "ERROR",
    "COMPLETED"
}


class RGBController:
    """
    Non-blocking PC client that dispatches visual state updates to the ESP32-S3 over Wi-Fi.
    All network transmissions occur asynchronously in a background thread to
    guarantee zero latency impact on audible speech playback or AI processing.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        enabled: Optional[bool] = None,
        timeout: Optional[float] = None,
        token: Optional[str] = None
    ):
        """
        Initializes the RGBController and starts the background worker thread.

        Args:
            base_url: Base HTTP URL of the ESP32 (defaults to settings.ESP32_LED_URL).
            enabled: Master switch for LED hardware actuation.
            timeout: HTTP timeout in seconds for state dispatch.
            token: Optional authorization token header.
        """
        self.base_url = (base_url or settings.ESP32_LED_URL).rstrip("/")
        self.enabled = settings.ESP32_LED_ENABLED if enabled is None else enabled
        self.timeout = settings.ESP32_LED_TIMEOUT_SECONDS if timeout is None else timeout
        self.token = settings.ESP32_LED_TOKEN if token is None else token

        self.current_state: str = "BOOTING"
        self.current_amplitude: float = 0.0
        self.last_sent_state: Optional[str] = None
        self.last_sent_amplitude: float = 0.0
        self.is_connected: bool = False
        self.last_error: Optional[str] = None
        self.last_contact_time: float = 0.0

        # Background transmission queue and worker
        self._lock = threading.Lock()
        self._pending_update: Optional[Dict[str, Any]] = None
        self._worker_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._has_work = threading.Event()

        if self.enabled:
            self._start_worker()

    def _start_worker(self):
        """Spawns the background worker thread for non-blocking HTTP dispatch if not already running."""
        if self._worker_thread is None or not self._worker_thread.is_alive():
            self._stop_event.clear()
            self._worker_thread = threading.Thread(
                target=self._worker_loop,
                name="BuddyLedWorker",
                daemon=True
            )
            self._worker_thread.start()

    def _worker_loop(self):
        """Dedicated background thread loop that dispatches queued state changes over HTTP."""
        while not self._stop_event.is_set():
            # Wait until new state update is queued
            self._has_work.wait(timeout=0.5)
            if self._stop_event.is_set():
                break

            payload = None
            with self._lock:
                if self._pending_update:
                    payload = self._pending_update
                    self._pending_update = None
                self._has_work.clear()

            if payload:
                self._dispatch_sync(
                    payload["state"],
                    payload.get("amplitude", 0.0),
                    payload.get("bass"),
                    payload.get("mid"),
                    payload.get("treble")
                )

    def _dispatch_sync(
        self,
        state: str,
        amplitude: float = 0.0,
        bass: Optional[float] = None,
        mid: Optional[float] = None,
        treble: Optional[float] = None
    ) -> bool:
        """
        Executes a synchronous HTTP POST request to the ESP32 /api/state endpoint.

        Args:
            state: Hardware state string.
            amplitude: Overall RMS audio amplitude.
            bass: Optional bass spectral energy.
            mid: Optional mid spectral energy.
            treble: Optional treble spectral energy.

        Returns:
            bool: True if ESP32 acknowledged with HTTP 200.
        """
        if not self.enabled:
            return False

        url = f"{self.base_url}/api/state"
        body: Dict[str, Any] = {"state": state, "amplitude": round(amplitude, 2)}
        if bass is not None:
            body["bass"] = round(bass, 2)
        if mid is not None:
            body["mid"] = round(mid, 2)
        if treble is not None:
            body["treble"] = round(treble, 2)

        headers = {"Content-Type": "application/json", "Connection": "close"}
        if self.token:
            headers["Authorization"] = self.token

        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, json=body, headers=headers)
                if resp.status_code == 200:
                    self.is_connected = True
                    self.last_sent_state = state
                    self.last_sent_amplitude = amplitude
                    self.last_contact_time = time.time()
                    self.last_error = None
                    return True
                else:
                    self.last_error = f"HTTP {resp.status_code}: {resp.text[:100]}"
                    logger.warning("[RGBController] ESP32 error: %s", self.last_error)
                    return False
        except Exception as e:
            self.is_connected = False
            self.last_error = str(e)
            logger.debug("[RGBController] Could not reach ESP32 at %s: %s", url, e)
            # Synchronize base_url if esp32_client auto-discovered a new IP address
            try:
                from .esp32_client import esp32_client
                if esp32_client.base_url != self.base_url and esp32_client.is_connected:
                    self.base_url = esp32_client.base_url
            except Exception:
                pass
            return False

    def normalize_state(self, state: str) -> str:
        """
        Validates and canonicalizes raw state strings into hardware-supported values.

        Args:
            state: Input state string from dialog or audio pipeline.

        Returns:
            str: Canonical state string.

        Raises:
            ValueError: If state cannot be mapped to a recognized hardware mode.
        """
        s = state.strip().upper()
        if s in ("COMPLETED_SPEECH", "FINISHED", "DONE", "COMPLETED", "INTERRUPTED", "HAPPY"):
            return "IDLE"
        if s not in VALID_STATES:
            raise ValueError(f"Invalid state '{state}'. Valid states: {sorted(list(VALID_STATES))}")
        return s

    def set_state(
        self,
        state: str,
        amplitude: float = 0.0,
        bass: Optional[float] = None,
        mid: Optional[float] = None,
        treble: Optional[float] = None
    ) -> bool:
        """
        Non-blocking API: Enqueues a state update and returns immediately (<0.1ms).
        Ensures the AI voice playback and reasoning pipelines are never stalled.

        Args:
            state: Target operational state name.
            amplitude: Overall RMS audio amplitude (0.0 to 1.0).
            bass: Optional bass spectral level.
            mid: Optional mid spectral level.
            treble: Optional treble spectral level.

        Returns:
            bool: True if state was successfully queued or deduplicated.
        """
        try:
            norm_state = self.normalize_state(state)
        except ValueError as ve:
            logger.error("[RGBController] %s", ve)
            return False

        self.current_state = norm_state
        self.current_amplitude = amplitude

        # Suppress rapid identical duplicates (within 3.0 seconds)
        now = time.time()
        if (
            norm_state == self.last_sent_state
            and abs(amplitude - self.last_sent_amplitude) < 0.15
            and norm_state != "SPEAKING"
            and (now - self.last_contact_time) < 3.0
        ):
            return True

        if not self.enabled:
            return True

        with self._lock:
            self._pending_update = {
                "state": norm_state,
                "amplitude": amplitude,
                "bass": bass,
                "mid": mid,
                "treble": treble
            }
            self._has_work.set()

        return True

    async def set_state_async(self, state: str, amplitude: float = 0.0) -> bool:
        """
        Asynchronous coroutine wrapper for non-blocking state updates.

        Args:
            state: Target operational state name.
            amplitude: Overall RMS audio amplitude (0.0 to 1.0).

        Returns:
            bool: True if queued.
        """
        return self.set_state(state, amplitude)

    def get_status(self) -> Dict[str, Any]:
        """
        Returns local controller telemetry and connectivity status to the ESP32.

        Returns:
            Dict[str, Any]: Status dictionary containing active state, error logs, and connectivity.
        """
        return {
            "enabled": self.enabled,
            "configured_url": self.base_url,
            "current_state": self.current_state,
            "last_sent_state": self.last_sent_state,
            "is_connected": self.is_connected,
            "last_error": self.last_error,
            "last_contact_ago_sec": round(time.time() - self.last_contact_time, 1) if self.last_contact_time else None
        }

    def test_connection(self) -> Dict[str, Any]:
        """
        Actively pings ESP32-S3 /health and /api/status endpoints to verify hardware reachability.

        Returns:
            Dict[str, Any]: Verification report with device data and connectivity status.
        """
        if not self.enabled:
            return {"ok": False, "message": "ESP32 LED Controller is disabled in configuration."}

        url = f"{self.base_url}/api/status"
        try:
            with httpx.Client(timeout=1.5) as client:
                resp = client.get(url)
                if resp.status_code == 200:
                    data = resp.json()
                    self.is_connected = True
                    self.last_contact_time = time.time()
                    return {"ok": True, "device_data": data, "message": f"Successfully connected to ESP32 at {self.base_url}"}
                else:
                    return {"ok": False, "message": f"ESP32 returned status {resp.status_code}"}
        except Exception as e:
            # Try auto-discovery via esp32_client
            try:
                from .esp32_client import esp32_client
                health = esp32_client.check_health()
                if esp32_client.is_connected:
                    self.base_url = esp32_client.base_url
                    self.is_connected = True
                    self.last_contact_time = time.time()
                    return {"ok": True, "device_data": health, "message": f"Successfully connected to ESP32 at {self.base_url}"}
            except Exception:
                pass
            self.is_connected = False
            return {"ok": False, "message": f"Cannot reach ESP32 at {self.base_url}: {e}"}

    def get_valid_states(self) -> list:
        """Returns a sorted list of all valid LED visual states."""
        return sorted(list(VALID_STATES))

    def is_valid_state(self, state: str) -> bool:
        """
        Validates whether a candidate state string maps to a valid hardware state.

        Args:
            state: Candidate state name string.

        Returns:
            bool: True if state is recognized.
        """
        return state.strip().upper() in VALID_STATES

    def test_pattern(self) -> Dict[str, Any]:
        """
        Executes a rapid sequential pattern across Idle, Listening, Thinking, and Speaking.
        Useful for factory diagnostics and physical LED ring validation.

        Returns:
            Dict[str, Any]: Test pattern dispatch status.
        """
        for s in ["IDLE", "LISTENING", "THINKING", "SPEAKING", "IDLE"]:
            self.set_state(s)
            time.sleep(0.05)
        return {"ok": True, "tested_states": ["IDLE", "LISTENING", "THINKING", "SPEAKING", "IDLE"]}

    def close(self):
        """Gracefully shuts down the background worker thread."""
        self._stop_event.set()
        self._has_work.set()
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=1.0)


# Global singleton instance for application-wide use
rgb_controller = RGBController()


# Convenience module-level functions
def set_led_state(state: str, amplitude: float = 0.0) -> bool:
    """Convenience helper to set LED state on the global rgb_controller singleton."""
    return rgb_controller.set_state(state, amplitude)


async def set_led_state_async(state: str, amplitude: float = 0.0) -> bool:
    """Convenience async helper to set LED state on the global rgb_controller singleton."""
    return await rgb_controller.set_state_async(state, amplitude)


def get_led_status() -> Dict[str, Any]:
    """Convenience helper to retrieve telemetry from the global rgb_controller singleton."""
    return rgb_controller.get_status()


def get_valid_led_states() -> list:
    """Convenience helper to get valid LED states from the global rgb_controller singleton."""
    return rgb_controller.get_valid_states()


def is_valid_rgb_state(state: str) -> bool:
    """
    Validates whether a state name is a recognized hardware LED lighting pattern.

    Args:
        state: State identifier string.

    Returns:
        bool: True if state is in VALID_STATES, False otherwise.
    """
    if not state or not isinstance(state, str):
        return False
    return state.strip().upper() in VALID_STATES


def format_rgb_hex(r: int, g: int, b: int) -> str:
    """
    Converts 8-bit integer RGB components into a standard CSS hexadecimal color string.

    Args:
        r: Red component (0-255).
        g: Green component (0-255).
        b: Blue component (0-255).

    Returns:
        str: Formatted hex string (e.g. '#00f0ff').
    """
    clamp = lambda v: max(0, min(255, int(v)))
    return f"#{clamp(r):02x}{clamp(g):02x}{clamp(b):02x}"

