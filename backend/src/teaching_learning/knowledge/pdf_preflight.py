"""Bounded PDF page-content decoding before pypdf text extraction."""

from __future__ import annotations

import base64
import binascii
import zlib
from collections.abc import Iterator

from pypdf._page import PageObject
from pypdf.filters import _LzwCodec  # type: ignore[attr-defined]
from pypdf.generic import ArrayObject, IndirectObject, StreamObject

PDF_MAX_ENCODED_CONTENT_BYTES = 8 * 1024 * 1024
PDF_MAX_DECODED_CONTENT_BYTES = 16 * 1024 * 1024
PDF_MAX_CONTENT_STREAM_RATIO = 100
_DECODE_CHUNK_BYTES = 64 * 1024


class PdfContentBudgetError(ValueError):
    """Raised before extraction when page content cannot be decoded safely."""


def preflight_pdf_page_contents(
    page: PageObject,
    *,
    max_encoded_bytes: int,
    max_decoded_bytes: int,
    max_compression_ratio: int,
) -> tuple[int, int]:
    """Decode page content with hard encoded, decoded, and ratio ceilings."""

    try:
        contents = page.raw_get("/Contents")
    except KeyError:
        return 0, 0
    total_encoded = 0
    total_decoded = 0
    for stream in _iter_content_streams(contents):
        encoded = bytes(stream._data)  # noqa: SLF001 - raw encoded bytes avoid get_data()
        total_encoded += len(encoded)
        if total_encoded > max_encoded_bytes:
            raise PdfContentBudgetError("document_pdf_content_stream_limit_exceeded")
        decoded = _decode_stream_bounded(
            stream,
            encoded,
            max_output_bytes=max_decoded_bytes - total_decoded,
        )
        decoded_length = len(decoded)
        total_decoded += decoded_length
        if total_decoded > max_decoded_bytes or decoded_length > max(
            len(encoded) * max_compression_ratio, 1
        ):
            raise PdfContentBudgetError("document_pdf_content_stream_limit_exceeded")
    if total_decoded > max(total_encoded * max_compression_ratio, 1):
        raise PdfContentBudgetError("document_pdf_content_stream_limit_exceeded")
    return total_encoded, total_decoded


def _resolve(value: object) -> object:
    while isinstance(value, IndirectObject):
        value = value.get_object()
    return value


def _iter_content_streams(value: object) -> Iterator[StreamObject]:
    resolved = _resolve(value)
    if isinstance(resolved, ArrayObject):
        for item in resolved:
            yield from _iter_content_streams(item)
        return
    if not isinstance(resolved, StreamObject):
        raise PdfContentBudgetError("document_parse_failed")
    yield resolved


def _decode_stream_bounded(
    stream: StreamObject, data: bytes, *, max_output_bytes: int
) -> bytes:
    if max_output_bytes < 0:
        raise PdfContentBudgetError("document_pdf_content_stream_limit_exceeded")
    filters = _resolve(stream.raw_get("/Filter")) if "/Filter" in stream else None
    if filters is None:
        names: list[object] = []
    elif isinstance(filters, ArrayObject):
        names = list(filters)
    else:
        names = [filters]
    decoded = data
    for raw_name in names:
        name = str(_resolve(raw_name))
        decoded = _decode_filter_bounded(name, decoded, max_output_bytes)
        _enforce_output_limit(decoded, max_output_bytes)
    _enforce_output_limit(decoded, max_output_bytes)
    return decoded


def _decode_filter_bounded(name: str, data: bytes, limit: int) -> bytes:
    if name in {"/FlateDecode", "/Fl"}:
        return _bounded_flate_decode(data, limit)
    if name in {"/ASCIIHexDecode", "/AHx"}:
        compact = b"".join(data.split()).split(b">", 1)[0]
        if len(compact) % 2:
            compact += b"0"
        try:
            return binascii.unhexlify(compact)
        except binascii.Error as error:
            raise PdfContentBudgetError("document_parse_failed") from error
    if name in {"/ASCII85Decode", "/A85"}:
        try:
            return base64.a85decode(data, adobe=b"~>" in data)
        except ValueError as error:
            raise PdfContentBudgetError("document_parse_failed") from error
    if name in {"/RunLengthDecode", "/RL"}:
        return _bounded_run_length_decode(data, limit)
    if name in {"/LZWDecode", "/LZW"}:
        try:
            return _LzwCodec(max_output_length=limit).decode(data)
        except Exception as error:
            if "limit" in str(error).lower():
                raise PdfContentBudgetError(
                    "document_pdf_content_stream_limit_exceeded"
                ) from error
            raise PdfContentBudgetError("document_parse_failed") from error
    raise PdfContentBudgetError("document_pdf_content_filter_unsupported")


def _bounded_flate_decode(data: bytes, limit: int) -> bytes:
    last_error: zlib.error | None = None
    for window_bits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
        try:
            return _bounded_zlib_attempt(data, limit, window_bits)
        except zlib.error as error:
            last_error = error
    raise PdfContentBudgetError("document_parse_failed") from last_error


def _bounded_zlib_attempt(data: bytes, limit: int, window_bits: int) -> bytes:
    decoder = zlib.decompressobj(window_bits)
    output = bytearray()
    for offset in range(0, len(data), _DECODE_CHUNK_BYTES):
        pending = data[offset : offset + _DECODE_CHUNK_BYTES]
        while pending:
            remaining = limit - len(output)
            output.extend(decoder.decompress(pending, remaining + 1))
            _enforce_output_limit(output, limit)
            pending = decoder.unconsumed_tail
    output.extend(decoder.flush(limit - len(output) + 1))
    _enforce_output_limit(output, limit)
    return bytes(output)


def _bounded_run_length_decode(data: bytes, limit: int) -> bytes:
    output = bytearray()
    index = 0
    while index < len(data):
        length = data[index]
        index += 1
        if length == 128:
            break
        if length < 128:
            count = length + 1
            output.extend(data[index : index + count])
            index += count
        else:
            if index >= len(data):
                raise PdfContentBudgetError("document_parse_failed")
            output.extend(bytes((data[index],)) * (257 - length))
            index += 1
        _enforce_output_limit(output, limit)
    return bytes(output)


def _enforce_output_limit(data: bytes | bytearray, limit: int) -> None:
    if len(data) > limit:
        raise PdfContentBudgetError("document_pdf_content_stream_limit_exceeded")
