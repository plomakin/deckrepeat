"""Minimal zstd bindings via ctypes (libzstd.so.1), stdlib only.

Provides decompress() with one-shot (known content size) and streaming
(unknown size) paths, plus compress() used by tests/exports.
"""

from __future__ import annotations

import ctypes
import ctypes.util

ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
_CONTENTSIZE_UNKNOWN = (1 << 64) - 1
_CONTENTSIZE_ERROR = (1 << 64) - 2

_lib = None
_load_error = ""


class ZstdError(Exception):
    pass


class _InBuffer(ctypes.Structure):
    _fields_ = [("src", ctypes.c_void_p), ("size", ctypes.c_size_t), ("pos", ctypes.c_size_t)]


class _OutBuffer(ctypes.Structure):
    _fields_ = [("dst", ctypes.c_void_p), ("size", ctypes.c_size_t), ("pos", ctypes.c_size_t)]


def _load():
    global _lib, _load_error
    if _lib is not None:
        return _lib
    candidates = ["libzstd.so.1", "/usr/lib/aarch64-linux-gnu/libzstd.so.1",
                  "/usr/lib/x86_64-linux-gnu/libzstd.so.1"]
    found = ctypes.util.find_library("zstd")
    if found:
        candidates.insert(0, found)
    for name in candidates:
        try:
            lib = ctypes.CDLL(name)
            break
        except OSError as exc:
            _load_error = str(exc)
    else:
        raise ZstdError("libzstd not available: " + _load_error)

    lib.ZSTD_isError.argtypes = [ctypes.c_size_t]
    lib.ZSTD_isError.restype = ctypes.c_uint
    lib.ZSTD_getErrorName.argtypes = [ctypes.c_size_t]
    lib.ZSTD_getErrorName.restype = ctypes.c_char_p
    lib.ZSTD_getFrameContentSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    lib.ZSTD_getFrameContentSize.restype = ctypes.c_ulonglong
    lib.ZSTD_decompress.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t]
    lib.ZSTD_decompress.restype = ctypes.c_size_t
    lib.ZSTD_compress.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
    lib.ZSTD_compress.restype = ctypes.c_size_t
    lib.ZSTD_compressBound.argtypes = [ctypes.c_size_t]
    lib.ZSTD_compressBound.restype = ctypes.c_size_t
    lib.ZSTD_createDStream.argtypes = []
    lib.ZSTD_createDStream.restype = ctypes.c_void_p
    lib.ZSTD_freeDStream.argtypes = [ctypes.c_void_p]
    lib.ZSTD_freeDStream.restype = ctypes.c_size_t
    lib.ZSTD_initDStream.argtypes = [ctypes.c_void_p]
    lib.ZSTD_initDStream.restype = ctypes.c_size_t
    lib.ZSTD_decompressStream.argtypes = [ctypes.c_void_p, ctypes.POINTER(_OutBuffer), ctypes.POINTER(_InBuffer)]
    lib.ZSTD_decompressStream.restype = ctypes.c_size_t
    lib.ZSTD_DStreamOutSize.argtypes = []
    lib.ZSTD_DStreamOutSize.restype = ctypes.c_size_t
    _lib = lib
    return lib


def available() -> bool:
    try:
        _load()
        return True
    except ZstdError:
        return False


def is_zstd(data: bytes) -> bool:
    return len(data) >= 4 and data[:4] == ZSTD_MAGIC


def _check(lib, code: int) -> int:
    if lib.ZSTD_isError(code):
        raise ZstdError(lib.ZSTD_getErrorName(code).decode("utf-8", "replace"))
    return code


def compress(data: bytes, level: int = 3) -> bytes:
    lib = _load()
    bound = lib.ZSTD_compressBound(len(data))
    dst = ctypes.create_string_buffer(bound)
    src = ctypes.create_string_buffer(data, len(data)) if data else ctypes.create_string_buffer(1)
    n = _check(lib, lib.ZSTD_compress(dst, bound, src, len(data), level))
    return dst.raw[:n]


def _decompress_stream(lib, data: bytes) -> bytes:
    ds = lib.ZSTD_createDStream()
    if not ds:
        raise ZstdError("ZSTD_createDStream failed")
    try:
        _check(lib, lib.ZSTD_initDStream(ds))
        src = ctypes.create_string_buffer(data, len(data))
        inb = _InBuffer(ctypes.cast(src, ctypes.c_void_p), len(data), 0)
        chunk = lib.ZSTD_DStreamOutSize() or (128 * 1024)
        outbuf = ctypes.create_string_buffer(chunk)
        parts = []
        while True:
            outb = _OutBuffer(ctypes.cast(outbuf, ctypes.c_void_p), chunk, 0)
            ret = _check(lib, lib.ZSTD_decompressStream(ds, ctypes.byref(outb), ctypes.byref(inb)))
            if outb.pos:
                parts.append(outbuf.raw[: outb.pos])
            if inb.pos >= inb.size and outb.pos < chunk:
                if ret != 0:
                    raise ZstdError("truncated zstd stream")
                break
            if ret == 0 and inb.pos >= inb.size:
                break
        return b"".join(parts)
    finally:
        lib.ZSTD_freeDStream(ds)


def decompress(data: bytes) -> bytes:
    lib = _load()
    if not data:
        return b""
    src = ctypes.create_string_buffer(data, len(data))
    size = lib.ZSTD_getFrameContentSize(src, len(data))
    if size == _CONTENTSIZE_ERROR:
        raise ZstdError("not a zstd frame")
    if size == _CONTENTSIZE_UNKNOWN or size > 2 * 1024 * 1024 * 1024:
        return _decompress_stream(lib, data)
    if size == 0:
        # may still be multi-frame; fall back to streaming
        return _decompress_stream(lib, data)
    dst = ctypes.create_string_buffer(int(size))
    try:
        n = _check(lib, lib.ZSTD_decompress(dst, int(size), src, len(data)))
    except ZstdError:
        return _decompress_stream(lib, data)
    return dst.raw[:n]
