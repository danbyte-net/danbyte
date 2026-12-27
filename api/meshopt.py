"""Reads packed numbers out of a file gltfpack compressed
(``EXT_meshopt_compression``, mode ``ATTRIBUTES``): just enough for the model
checks to look at the first frame of an animation. The browser decodes the
whole model with its own decoder.

The format: https://github.com/KhronosGroup/glTF/blob/main/extensions/2.0/Vendor/EXT_meshopt_compression/README.md
"""
from __future__ import annotations

import math
import struct


def _group(src: bytes, at: int, mode: int) -> tuple[list[int], int]:
    """Sixteen deltas packed at ``at``, and where the next group starts."""
    if mode == 0:
        return [0] * 16, at
    if mode == 3:
        return list(src[at:at + 16]), at + 16
    bits = 2 * mode
    per, full = 8 // bits, (1 << bits) - 1
    extra = at + 16 // per
    out = []
    for i in range(16):
        v = src[at + i // per] >> (8 - bits - (i % per) * bits) & full
        if v == full:
            v = src[extra]
            extra += 1
        out.append(v)
    return out, extra


def decode_attributes(src: bytes, count: int, stride: int, filter_: str = "NONE",
                      *, limit: int | None = None) -> bytes:
    """The first ``limit`` elements (all of them by default), ``stride`` bytes
    each. ValueError or IndexError when the data is not that format."""
    if not src or src[0] != 0xA0:
        raise ValueError("Not a packed attribute stream.")
    if not 0 < stride <= 256 or stride % 4 or count <= 0:
        raise ValueError("Not a stride the format has.")
    want = min(count, limit or count)
    block_max = min((0x2000 // stride) & ~0xF, 0x100)
    last = list(src[len(src) - stride:])
    out = bytearray()
    at = 1
    while len(out) < want * stride:
        n = min(count - len(out) // stride, block_max)
        groups = (n + 15) // 16
        block = bytearray(n * stride)
        for k in range(stride):
            head = at
            at += (groups + 3) // 4
            for g in range(groups):
                deltas, at = _group(src, at, src[head + g // 4] >> (g % 4 * 2) & 3)
                for i, d in enumerate(deltas):
                    if g * 16 + i >= n:
                        break
                    last[k] = (last[k] + ((d >> 1) ^ -(d & 1))) & 0xFF
                    block[(g * 16 + i) * stride + k] = last[k]
        out += block
    return _unfilter(bytes(out[:want * stride]), stride, filter_)


def _unfilter(raw: bytes, stride: int, filter_: str) -> bytes:
    if filter_ == "NONE":
        return raw
    if filter_ == "EXPONENTIAL":
        out = []
        for (v,) in struct.iter_unpack("<i", raw):
            mantissa = (v & 0xFFFFFF) - ((v & 0x800000) << 1)
            out.append(math.ldexp(mantissa, v >> 24))
        return struct.pack(f"<{len(out)}f", *out)
    if filter_ == "QUATERNION" and stride == 8:
        turned: list[int] = []
        for a, b, c, w in struct.iter_unpack("<4h", raw):
            scale = math.sqrt(0.5) / (w | 3)
            x, y, z = a * scale, b * scale, c * scale
            full = math.sqrt(max(0.0, 1 - x * x - y * y - z * z))
            q = [0] * 4
            for i, v in enumerate((full, x, y, z)):
                q[((w & 3) + i) % 4] = round(v * 32767)
            turned += q
        return struct.pack(f"<{len(turned)}h", *turned)
    raise ValueError(f"Filter {filter_} is not read here.")
