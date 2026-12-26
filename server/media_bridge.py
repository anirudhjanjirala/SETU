"""Phase 21 — Pure-Python realtime media bridge (PCM16 8/16/24kHz resampling, G.711 mu-law/A-law, bounded queue).

Zero dependency on deprecated stdlib audioop (Python 3.14 safe).
Does NOT connect to any external PSTN/SIP carrier.
"""

from __future__ import annotations

import array
from collections import deque
from dataclasses import dataclass

SUPPORTED_RATES = {8000, 16000, 24000}


def _clamp16(sample: int) -> int:
    return -32768 if sample < -32768 else 32767 if sample > 32767 else sample


def linear_to_ulaw(pcm16: bytes) -> bytes:
    """ITU-T G.711 mu-law encoder (PCM16 little-endian -> 8-bit mu-law)."""
    samples = array.array("h")
    samples.frombytes(pcm16)
    out = bytearray(len(samples))
    bias = 0x84
    clip = 32635
    for idx, s in enumerate(samples):
        sign = 0x80 if s < 0 else 0
        if s < 0:
            s = -s
        if s > clip:
            s = clip
        s += bias
        exp = 7
        mask = 0x4000
        while exp > 0 and (s & mask) == 0:
            exp -= 1
            mask >>= 1
        mantissa = (s >> (exp + 3)) & 0x0F
        out[idx] = (~(sign | (exp << 4) | mantissa)) & 0xFF
    return bytes(out)


def ulaw_to_linear(data: bytes) -> bytes:
    """ITU-T G.711 mu-law decoder (8-bit mu-law -> PCM16 little-endian)."""
    out = array.array("h", [0] * len(data))
    for idx, b in enumerate(data):
        b = (~b) & 0xFF
        sign = b & 0x80
        exp = (b >> 4) & 0x07
        mant = b & 0x0F
        sample = ((mant << 3) + 0x84) << exp
        sample -= 0x84
        out[idx] = _clamp16(-sample if sign else sample)
    return out.tobytes()


def linear_to_alaw(pcm16: bytes) -> bytes:
    """ITU-T G.711 A-law encoder (PCM16 little-endian -> 8-bit A-law)."""
    samples = array.array("h")
    samples.frombytes(pcm16)
    out = bytearray(len(samples))
    for idx, s in enumerate(samples):
        sign = 0x00
        if s < 0:
            sign = 0x80
            s = -s - 1 if s > -32768 else 32767
        if s > 32767:
            s = 32767
        if s >= 256:
            exp = 7
            mask = 0x4000
            while exp > 1 and (s & mask) == 0:
                exp -= 1
                mask >>= 1
            mant = (s >> (exp + 3)) & 0x0F
            byte = (exp << 4) | mant
        else:
            byte = s >> 4
        out[idx] = (byte | sign) ^ 0x55
    return bytes(out)


def alaw_to_linear(data: bytes) -> bytes:
    """ITU-T G.711 A-law decoder (8-bit A-law -> PCM16 little-endian)."""
    out = array.array("h", [0] * len(data))
    for idx, b in enumerate(data):
        b ^= 0x55
        sign = b & 0x80
        exp = (b >> 4) & 0x07
        mant = b & 0x0F
        if exp == 0:
            sample = (mant << 4) + 8
        else:
            sample = ((mant << 4) + 0x108) << (exp - 1)
        out[idx] = _clamp16(-sample if sign else sample)
    return out.tobytes()


def resample_pcm16(pcm16: bytes, src_rate: int, dst_rate: int) -> bytes:
    """Linear interpolation PCM16 resampler between 8k/16k/24k Hz preserving exact duration."""
    if src_rate not in SUPPORTED_RATES or dst_rate not in SUPPORTED_RATES:
        raise ValueError(f"Unsupported sample rate conversion: {src_rate} -> {dst_rate}")
    if src_rate == dst_rate or not pcm16:
        return pcm16
    src = array.array("h")
    src.frombytes(pcm16)
    n_src = len(src)
    if n_src == 0:
        return b""
    n_dst = max(1, int(round(n_src * (dst_rate / src_rate))))
    dst = array.array("h", [0] * n_dst)
    ratio = (n_src - 1) / max(1, n_dst - 1) if n_dst > 1 else 0.0
    for i in range(n_dst):
        pos = i * ratio
        lo = int(pos)
        hi = min(n_src - 1, lo + 1)
        frac = pos - lo
        val = int(round(src[lo] * (1.0 - frac) + src[hi] * frac))
        dst[i] = _clamp16(val)
    return dst.tobytes()


@dataclass
class MediaFrame:
    seq: int
    payload: bytes
    sample_rate: int
    encoding: str = "pcm16"


class MediaFrameQueue:
    """Bounded FIFO playback queue with barge-in flush and backpressure drop accounting."""

    def __init__(self, max_frames: int = 50):
        self.max_frames = max(1, max_frames)
        self._q: deque[MediaFrame] = deque()
        self.dropped_frames = 0
        self.flushed_frames = 0
        self.last_seq = -1

    def push(self, frame: MediaFrame) -> bool:
        if frame.seq <= self.last_seq:
            self.dropped_frames += 1
            return False
        if len(self._q) >= self.max_frames:
            self._q.popleft()
            self.dropped_frames += 1
        self._q.append(frame)
        self.last_seq = frame.seq
        return True

    def pop(self) -> MediaFrame | None:
        return self._q.popleft() if self._q else None

    def flush(self) -> int:
        count = len(self._q)
        self._q.clear()
        self.flushed_frames += count
        return count

    def __len__(self) -> int:
        return len(self._q)
