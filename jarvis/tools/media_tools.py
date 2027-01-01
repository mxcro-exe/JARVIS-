"""Media playback tools (system media keys)."""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from .registry import RISK_SAFE, tool

_VK_MEDIA = {
    "next": 0xB0,
    "previous": 0xB1,
    "stop": 0xB2,
    "play_pause": 0xB3,
    "play": 0xB3,
    "pause": 0xB3,
}

_KEYEVENTF_KEYUP = 0x0002
_INPUT_KEYBOARD = 1


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_ulong),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("padding", ctypes.c_ubyte * 24)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUTUNION)]


def _send_virtual_key(vk: int) -> None:
    user32 = ctypes.windll.user32
    down = _INPUT(type=_INPUT_KEYBOARD, union=_INPUTUNION(ki=_KEYBDINPUT(wVk=vk, wScan=0, dwFlags=0, time=0, dwExtraInfo=0)))
    up = _INPUT(type=_INPUT_KEYBOARD, union=_INPUTUNION(ki=_KEYBDINPUT(wVk=vk, wScan=0, dwFlags=_KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)))
    size = ctypes.sizeof(_INPUT)
    user32.SendInput(1, ctypes.byref(down), size)
    user32.SendInput(1, ctypes.byref(up), size)


@tool(
    name="media_control",
    description="Control media playback (play/pause, next track, previous track, stop) "
    "for Spotify, browsers or any media app.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["play_pause", "next", "previous", "stop"]},
        },
        "required": ["action"],
    },
    aliases=["play_pause", "next_track", "previous_track"],
)
def media_control(ctx, action: str) -> dict:
    vk = _VK_MEDIA.get(action.lower())
    if vk is None:
        raise ValueError(f"unknown action: {action}")
    _send_virtual_key(vk)
    return {"action": action, "sent": True}
