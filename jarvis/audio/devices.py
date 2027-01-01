"""Microphone enumeration and selection (sounddevice)."""
from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger("jarvis.audio.devices")


class AudioDeviceError(RuntimeError):
    pass


@dataclass
class DeviceInfo:
    index: int
    name: str
    channels: int
    sample_rate: float
    is_default: bool


def list_input_devices() -> list[DeviceInfo]:
    try:
        import sounddevice as sd
    except ImportError as exc:
        raise AudioDeviceError("sounddevice is not installed. Run: pip install sounddevice") from exc
    try:
        devices = sd.query_devices()
    except Exception as exc:
        raise AudioDeviceError(f"Could not query audio devices: {exc}") from exc
    default_index = None
    try:
        default_index = sd.default.device[0]
    except Exception:
        default_index = None
    result = []
    for index, device in enumerate(devices):
        if device.get("max_input_channels", 0) > 0:
            result.append(DeviceInfo(
                index=index,
                name=str(device.get("name", f"device {index}")),
                channels=int(device.get("max_input_channels", 1)),
                sample_rate=float(device.get("default_samplerate", 16000)),
                is_default=index == default_index,
            ))
    if not result:
        raise AudioDeviceError("No microphone found. Connect one and check Windows sound settings.")
    return result


def resolve_input_device(preference: int | str | None, sample_rate: int) -> int | None:
    """Return the sounddevice input index for a preference (index, name substring or None=default)."""
    devices = list_input_devices()
    if preference is None:
        return None
    if isinstance(preference, int):
        if any(d.index == preference for d in devices):
            return preference
        logger.warning("Audio device index %s not found; using default", preference)
        return None
    needle = str(preference).strip().lower()
    for device in devices:
        if needle in device.name.lower():
            return device.index
    logger.warning("No microphone matching '%s'; using default", preference)
    return None
