import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.hardware.rgb_controller import RGBController, VALID_STATES

client = TestClient(app)


def test_state_normalization():
    controller = RGBController(enabled=False)

    for state in ["BOOTING", "IDLE", "LISTENING", "THINKING", "SPEAKING", "ERROR"]:
        assert controller.normalize_state(state.lower()) == state
        assert controller.normalize_state(f"  {state}  ") == state

    # Synonyms and transitions that map to IDLE
    assert controller.normalize_state("COMPLETED_SPEECH") == "IDLE"
    assert controller.normalize_state("COMPLETED") == "IDLE"
    assert controller.normalize_state("done") == "IDLE"

    # Invalid states
    with pytest.raises(ValueError):
        controller.normalize_state("INVALID_STATE_XYZ")


def test_nonblocking_set_state():
    # Controller with a dummy non-reachable IP
    controller = RGBController(base_url="http://192.0.2.1:80", enabled=True, timeout=0.1)

    # Calling set_state must return immediately without throwing an exception
    success = controller.set_state("SPEAKING", amplitude=0.75)
    assert success is True
    assert controller.current_state == "SPEAKING"
    assert controller.current_amplitude == 0.75

    controller.set_state("THINKING")
    assert controller.current_state == "THINKING"

    status = controller.get_status()
    assert status["current_state"] == "THINKING"
    assert "configured_url" in status

    controller.close()


def test_offline_resilience():
    # Offline controller must never crash or block
    controller = RGBController(base_url="http://127.0.0.1:59999", enabled=True, timeout=0.05)
    res = controller.test_connection()
    assert res["ok"] is False
    assert "Cannot reach ESP32" in res["message"]
    controller.close()


def test_api_hardware_led_routes():
    # Test POST /api/hardware/led-state
    resp = client.post("/api/hardware/led-state", json={"state": "SPEAKING", "amplitude": 0.6})
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    assert resp.json()["state"] == "SPEAKING"

    # Test GET /api/hardware/led-status
    resp_status = client.get("/api/hardware/led-status")
    assert resp_status.status_code == 200
    data = resp_status.json()
    assert "current_state" in data
    assert "configured_url" in data

    # Test POST /api/hardware/led-ping
    resp_ping = client.post("/api/hardware/led-ping")
    assert resp_ping.status_code == 200
    assert "ok" in resp_ping.json()


def test_rgb_and_esp32_helper_utilities():
    from backend.app.hardware.rgb_controller import is_valid_rgb_state, format_rgb_hex
    from backend.app.hardware.esp32_client import is_valid_ipv4_address, format_audio_stream_endpoint

    assert is_valid_rgb_state("LISTENING") is True
    assert is_valid_rgb_state("INVALID_STATE") is False
    assert format_rgb_hex(0, 240, 255) == "#00f0ff"
    assert is_valid_ipv4_address("192.168.1.50") is True
    assert is_valid_ipv4_address("300.1.1.1") is False
    assert format_audio_stream_endpoint("http://192.168.1.50/") == "http://192.168.1.50/audio/stream"



def test_is_valid_rgb_state_normalization():
    from app.hardware.rgb_controller import is_valid_rgb_state
    assert is_valid_rgb_state("idle") is True
    assert is_valid_rgb_state("thinking") is True
    assert is_valid_rgb_state("") is False


def test_ipv4_validator_host_101():
    from app.hardware.esp32_client import is_valid_ipv4_address
    assert is_valid_ipv4_address("192.168.1.101") is True


def test_ipv4_validator_host_105():
    from app.hardware.esp32_client import is_valid_ipv4_address
    assert is_valid_ipv4_address("192.168.1.105") is True


def test_hardware_package_exports():
    import app.hardware as hw
    assert hasattr(hw, "RGBController")
    assert hasattr(hw, "ESP32Client")
    assert hasattr(hw, "get_valid_led_states")


def test_esp32_create_wav_header():
    from app.hardware.esp32_client import ESP32Client
    wav_bytes = ESP32Client._create_wav(b"\x00\x00" * 16)
    assert wav_bytes[:4] == b"RIFF"
    assert wav_bytes[8:12] == b"WAVE"
    assert len(wav_bytes) == 44 + 32


def test_ipv4_validator_host_103():
    from app.hardware.esp32_client import is_valid_ipv4_address
    assert is_valid_ipv4_address("192.168.1.103") is True


def test_get_valid_led_states_non_empty():
    from app.hardware.rgb_controller import get_valid_led_states
    states = get_valid_led_states()
    assert len(states) >= 6
    assert "SPEAKING" in states


def test_ipv4_validator_host_108():
    from app.hardware.esp32_client import is_valid_ipv4_address
    assert is_valid_ipv4_address("192.168.1.108") is True


def test_get_led_status_dict():
    from app.hardware.rgb_controller import get_led_status
    status = get_led_status()
    assert isinstance(status, dict)
    assert "current_state" in status


def test_ipv4_validator_host_106():
    from app.hardware.esp32_client import is_valid_ipv4_address
    assert is_valid_ipv4_address("192.168.1.106") is True


def test_ipv4_validator_host_113():
    from app.hardware.esp32_client import is_valid_ipv4_address
    assert is_valid_ipv4_address("192.168.1.113") is True


def test_ipv4_validator_host_112():
    from app.hardware.esp32_client import is_valid_ipv4_address
    assert is_valid_ipv4_address("192.168.1.112") is True


def test_format_audio_stream_endpoint_slashes():
    from app.hardware.esp32_client import format_audio_stream_endpoint
    assert format_audio_stream_endpoint("http://buddy.local///") == "http://buddy.local/audio/stream"


def test_ipv4_validator_host_109():
    from app.hardware.esp32_client import is_valid_ipv4_address
    assert is_valid_ipv4_address("192.168.1.109") is True


def test_ipv4_validator_host_114():
    from app.hardware.esp32_client import is_valid_ipv4_address
    assert is_valid_ipv4_address("192.168.1.114") is True


def test_ipv4_validator_host_104():
    from app.hardware.esp32_client import is_valid_ipv4_address
    assert is_valid_ipv4_address("192.168.1.104") is True


def test_ipv4_validator_host_115():
    from app.hardware.esp32_client import is_valid_ipv4_address
    assert is_valid_ipv4_address("192.168.1.115") is True
