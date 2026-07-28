"""Bounded traversal and decoding for PDF text-extraction resources."""

from __future__ import annotations

import base64
import binascii
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field

from pypdf._page import PageObject
from pypdf.filters import _LzwCodec  # type: ignore[attr-defined]
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, StreamObject

PDF_MAX_ENCODED_CONTENT_BYTES = 8 * 1024 * 1024
PDF_MAX_DECODED_CONTENT_BYTES = 16 * 1024 * 1024
PDF_MAX_CONTENT_STREAM_RATIO = 100
PDF_MAX_TEXT_GRAPH_DEPTH = 32
PDF_MAX_TEXT_GRAPH_OBJECTS = 10_000
_DECODE_CHUNK_BYTES = 64 * 1024
_ObjectKey = tuple[object, ...]
_SemanticKey = tuple[_ObjectKey, str]


class PdfContentBudgetError(ValueError):
    """Raised before extraction when the reachable text graph is unsafe."""


@dataclass
class PdfTextExtractionPreflight:
    """Share stream and graph budgets across every page and reachable resource."""

    max_encoded_bytes: int
    max_decoded_bytes: int
    max_compression_ratio: int
    max_depth: int = PDF_MAX_TEXT_GRAPH_DEPTH
    max_objects: int = PDF_MAX_TEXT_GRAPH_OBJECTS
    total_encoded: int = 0
    total_decoded: int = 0
    object_count: int = 0
    _visited: set[_SemanticKey] = field(default_factory=set)
    _active: set[_ObjectKey] = field(default_factory=set)
    _counted: set[_ObjectKey] = field(default_factory=set)
    _decoded_streams: set[_ObjectKey] = field(default_factory=set)

    def preflight_page(self, page: PageObject) -> None:
        """Visit content, Form XObjects, and font streams used by extraction."""

        try:
            self._visit_contents(page.raw_get("/Contents"), depth=0)
        except KeyError:
            pass
        resources = page.get_inherited(key="/Resources", default=None)
        if resources is not None:
            self._visit_resources(resources, depth=0)

    def _visit(
        self,
        value: object,
        *,
        depth: int,
        role: str,
        handler: Callable[[object, int], None],
    ) -> None:
        if depth > self.max_depth:
            self._graph_limit()
        key, resolved = self._object_key_and_value(value)
        if key is None:
            handler(resolved, depth)
            return
        if key in self._active:
            self._graph_limit()
        semantic_key = (key, role)
        if semantic_key in self._visited:
            return
        if key not in self._counted:
            self.object_count += 1
            if self.object_count > self.max_objects:
                self._graph_limit()
            self._counted.add(key)
        self._active.add(key)
        try:
            handler(resolved, depth)
        finally:
            self._active.discard(key)
        self._visited.add(semantic_key)

    def _object_key_and_value(self, value: object) -> tuple[_ObjectKey | None, object]:
        reference = (
            value
            if isinstance(value, IndirectObject)
            else getattr(value, "indirect_reference", None)
        )
        if isinstance(reference, IndirectObject):
            key: _ObjectKey = (
                "indirect",
                id(reference.pdf),
                reference.idnum,
                reference.generation,
            )
            return key, reference.get_object()
        if isinstance(value, (ArrayObject, DictionaryObject, StreamObject)):
            return ("direct", id(value)), value
        return None, value

    def _visit_contents(self, value: object, *, depth: int) -> None:
        def handle(resolved: object, current_depth: int) -> None:
            if isinstance(resolved, ArrayObject):
                for item in resolved:
                    self._visit_contents(item, depth=current_depth + 1)
                return
            if not isinstance(resolved, StreamObject):
                raise PdfContentBudgetError("document_parse_failed")
            self._preflight_stream(resolved, depth=current_depth + 1)

        self._visit(value, depth=depth, role="contents", handler=handle)

    def _visit_resources(self, value: object, *, depth: int) -> None:
        def handle(resolved: object, current_depth: int) -> None:
            if not isinstance(resolved, DictionaryObject):
                raise PdfContentBudgetError("document_parse_failed")
            if "/Font" in resolved:
                self._visit_mapping(
                    resolved.raw_get("/Font"),
                    depth=current_depth + 1,
                    role="font_mapping",
                    child_visitor=self._visit_font,
                )
            if "/XObject" in resolved:
                self._visit_mapping(
                    resolved.raw_get("/XObject"),
                    depth=current_depth + 1,
                    role="xobject_mapping",
                    child_visitor=self._visit_xobject,
                )

        self._visit(value, depth=depth, role="resources", handler=handle)

    def _visit_mapping(
        self,
        value: object,
        *,
        depth: int,
        role: str,
        child_visitor: Callable[..., None],
    ) -> None:
        def handle(resolved: object, current_depth: int) -> None:
            if not isinstance(resolved, DictionaryObject):
                raise PdfContentBudgetError("document_parse_failed")
            for child in resolved.values():
                child_visitor(child, depth=current_depth + 1)

        self._visit(value, depth=depth, role=role, handler=handle)

    def _visit_font(self, value: object, *, depth: int) -> None:
        def handle(resolved: object, current_depth: int) -> None:
            if not isinstance(resolved, DictionaryObject):
                raise PdfContentBudgetError("document_parse_failed")
            if "/ToUnicode" in resolved:
                self._visit_font_stream(
                    resolved.raw_get("/ToUnicode"), depth=current_depth + 1
                )
                return
            if str(resolved.get("/Subtype", "")) != "/Type1":
                return
            if "/FontDescriptor" in resolved:
                self._visit_font_descriptor(
                    resolved.raw_get("/FontDescriptor"), depth=current_depth + 1
                )

        self._visit(value, depth=depth, role="font", handler=handle)

    def _visit_font_descriptor(self, value: object, *, depth: int) -> None:
        def handle(resolved: object, current_depth: int) -> None:
            if not isinstance(resolved, DictionaryObject):
                raise PdfContentBudgetError("document_parse_failed")
            if "/FontFile" in resolved:
                self._visit_font_stream(
                    resolved.raw_get("/FontFile"), depth=current_depth + 1
                )

        self._visit(value, depth=depth, role="font_descriptor", handler=handle)

    def _visit_font_stream(self, value: object, *, depth: int) -> None:
        def handle(resolved: object, current_depth: int) -> None:
            if not isinstance(resolved, StreamObject):
                raise PdfContentBudgetError("document_parse_failed")
            self._preflight_stream(resolved, depth=current_depth + 1)

        self._visit(value, depth=depth, role="font_stream", handler=handle)

    def _visit_xobject(self, value: object, *, depth: int) -> None:
        def handle(resolved: object, current_depth: int) -> None:
            if not isinstance(resolved, StreamObject):
                raise PdfContentBudgetError("document_parse_failed")
            if str(resolved.get("/Subtype", "")) == "/Image":
                return
            self._preflight_stream(resolved, depth=current_depth + 1)
            if "/Resources" in resolved:
                self._visit_resources(
                    resolved.raw_get("/Resources"), depth=current_depth + 1
                )

        self._visit(value, depth=depth, role="xobject", handler=handle)

    def _preflight_stream(self, stream: StreamObject, *, depth: int) -> None:
        if depth > self.max_depth:
            self._graph_limit()
        key, _ = self._object_key_and_value(stream)
        if key is not None and key in self._decoded_streams:
            return
        encoded = bytes(stream._data)  # noqa: SLF001 - avoids unbounded get_data()
        self.total_encoded += len(encoded)
        if self.total_encoded > self.max_encoded_bytes:
            self._stream_limit()
        decoded = _decode_stream_bounded(
            stream,
            encoded,
            max_output_bytes=self.max_decoded_bytes - self.total_decoded,
            max_filter_depth=self.max_depth - depth,
        )
        decoded_length = len(decoded)
        self.total_decoded += decoded_length
        if self.total_decoded > self.max_decoded_bytes or decoded_length > max(
            len(encoded) * self.max_compression_ratio, 1
        ):
            self._stream_limit()
        if self.total_decoded > max(self.total_encoded * self.max_compression_ratio, 1):
            self._stream_limit()
        if key is not None:
            self._decoded_streams.add(key)

    @staticmethod
    def _stream_limit() -> None:
        raise PdfContentBudgetError("document_pdf_content_stream_limit_exceeded")

    @staticmethod
    def _graph_limit() -> None:
        raise PdfContentBudgetError("document_pdf_object_graph_limit_exceeded")


def preflight_pdf_page_contents(
    page: PageObject,
    *,
    max_encoded_bytes: int,
    max_decoded_bytes: int,
    max_compression_ratio: int,
    max_depth: int = PDF_MAX_TEXT_GRAPH_DEPTH,
    max_objects: int = PDF_MAX_TEXT_GRAPH_OBJECTS,
) -> tuple[int, int]:
    """Compatibility wrapper for preflighting one page with fresh budgets."""

    preflight = PdfTextExtractionPreflight(
        max_encoded_bytes=max_encoded_bytes,
        max_decoded_bytes=max_decoded_bytes,
        max_compression_ratio=max_compression_ratio,
        max_depth=max_depth,
        max_objects=max_objects,
    )
    preflight.preflight_page(page)
    return preflight.total_encoded, preflight.total_decoded


def _decode_stream_bounded(
    stream: StreamObject,
    data: bytes,
    *,
    max_output_bytes: int,
    max_filter_depth: int,
) -> bytes:
    if max_output_bytes < 0:
        raise PdfContentBudgetError("document_pdf_content_stream_limit_exceeded")
    filters = stream.raw_get("/Filter") if "/Filter" in stream else None
    names = _flatten_filter_names(filters, max_depth=max_filter_depth)
    decoded = data
    for name in names:
        decoded = _decode_filter_bounded(name, decoded, max_output_bytes)
        _enforce_output_limit(decoded, max_output_bytes)
    _enforce_output_limit(decoded, max_output_bytes)
    return decoded


def _flatten_filter_names(value: object, *, max_depth: int) -> list[str]:
    names: list[str] = []
    active: set[_ObjectKey] = set()

    def visit(item: object, depth: int) -> None:
        if depth > max_depth:
            raise PdfContentBudgetError("document_pdf_object_graph_limit_exceeded")
        if isinstance(item, IndirectObject):
            key: _ObjectKey = ("indirect", id(item.pdf), item.idnum, item.generation)
            if key in active:
                raise PdfContentBudgetError("document_pdf_object_graph_limit_exceeded")
            active.add(key)
            try:
                visit(item.get_object(), depth + 1)
            finally:
                active.remove(key)
            return
        if isinstance(item, ArrayObject):
            key = ("direct", id(item))
            if key in active:
                raise PdfContentBudgetError("document_pdf_object_graph_limit_exceeded")
            active.add(key)
            try:
                for child in item:
                    visit(child, depth + 1)
            finally:
                active.remove(key)
            return
        if item is not None:
            names.append(str(item))

    visit(value, 0)
    return names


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
