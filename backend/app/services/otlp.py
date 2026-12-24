import base64
import binascii
import json
import math
import zlib
from typing import Any

from google.protobuf import json_format
from google.protobuf.message import DecodeError
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest, ExportLogsServiceResponse
from opentelemetry.proto.common.v1.common_pb2 import AnyValue
from opentelemetry.proto.logs.v1.logs_pb2 import LogRecord

from app.services.event_validation import EventRejected, ValidatedEvent, parse_event_json, validate_envelope

PROTOBUF = 'application/x-protobuf'
JSON = 'application/json'
NANOS_PER_MILLI = 1_000_000
MAX_GZIP_MEMBERS = 100
MAX_LOG_RECORDS = 30_000


class UndecodableRequest(Exception):
    pass


class RequestTooLarge(Exception):
    pass


def decompress(body: bytes, content_encoding: str | None, max_bytes: int) -> bytes:
    encoding = (content_encoding or 'identity').strip().lower()
    if encoding in ('', 'identity'):
        if len(body) > max_bytes:
            raise RequestTooLarge()
        return body
    if encoding != 'gzip':
        raise UndecodableRequest(f'unsupported Content-Encoding {encoding}')
    chunks: list[bytes] = []
    size = 0
    remaining = body
    for _ in range(MAX_GZIP_MEMBERS):
        decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            chunk = decompressor.decompress(remaining, max_bytes + 1 - size)
        except zlib.error:
            raise UndecodableRequest('invalid gzip body') from None
        chunks.append(chunk)
        size += len(chunk)
        if size > max_bytes or decompressor.unconsumed_tail:
            raise RequestTooLarge()
        if not decompressor.eof:
            raise UndecodableRequest('truncated gzip body')
        remaining = decompressor.unused_data.lstrip(b'\x00')
        if not remaining:
            return b''.join(chunks)
    raise UndecodableRequest('too many gzip members')


def _children(container: Any, *keys: str) -> list[dict]:
    if not isinstance(container, dict):
        return []
    for key in keys:
        value = container.get(key)
        if value is not None:
            if not isinstance(value, list):
                raise UndecodableRequest(f'{key} must be a list')
            return [item for item in value if isinstance(item, dict)]
    return []


def _hex_ids_to_base64(document: dict) -> None:
    for resource_logs in _children(document, 'resourceLogs', 'resource_logs'):
        for scope_logs in _children(resource_logs, 'scopeLogs', 'scope_logs'):
            for record in _children(scope_logs, 'logRecords', 'log_records'):
                for key in ('traceId', 'trace_id', 'spanId', 'span_id'):
                    value = record.get(key)
                    if isinstance(value, str) and value:
                        try:
                            record[key] = base64.b64encode(bytes.fromhex(value)).decode('ascii')
                        except ValueError:
                            raise UndecodableRequest(f'{key} is not hex encoded') from None


def parse_request(body: bytes, media_type: str) -> ExportLogsServiceRequest:
    request = ExportLogsServiceRequest()
    if media_type == PROTOBUF:
        try:
            request.ParseFromString(body)
        except DecodeError:
            raise UndecodableRequest('invalid protobuf body') from None
        return request
    try:
        document = json.loads(body)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise UndecodableRequest('invalid JSON body') from None
    if not isinstance(document, dict):
        raise UndecodableRequest('body must be a JSON object')
    _hex_ids_to_base64(document)
    try:
        json_format.ParseDict(document, request, ignore_unknown_fields=True)
    except (json_format.ParseError, binascii.Error, RecursionError):
        raise UndecodableRequest('invalid OTLP/JSON body') from None
    return request


def any_value_to_python(value: AnyValue) -> Any:
    kind = value.WhichOneof('value')
    if kind is None:
        return None
    if kind == 'string_value':
        return value.string_value
    if kind == 'bool_value':
        return value.bool_value
    if kind == 'int_value':
        return value.int_value
    if kind == 'double_value':
        if not math.isfinite(value.double_value):
            raise EventRejected(422, 'schema_invalid', 'body contains a non-finite number')
        return value.double_value
    if kind == 'array_value':
        return [any_value_to_python(item) for item in value.array_value.values]
    if kind == 'kvlist_value':
        return {item.key: any_value_to_python(item.value) for item in value.kvlist_value.values}
    raise ValueError(f'unsupported body value {kind}')


def _record_envelope(record: LogRecord, max_event_bytes: int) -> dict[str, Any]:
    kind = record.body.WhichOneof('value')
    if kind == 'string_value':
        raw = record.body.string_value.encode('utf-8')
        if len(raw) > max_event_bytes:
            raise EventRejected(413, 'too_large', 'event exceeds the size limit')
        return parse_event_json(raw)
    if kind == 'kvlist_value':
        try:
            envelope = any_value_to_python(record.body)
        except ValueError:
            raise EventRejected(400, 'invalid_envelope', 'body contains unsupported values') from None
        if len(json.dumps(envelope, ensure_ascii=False).encode('utf-8')) > max_event_bytes:
            raise EventRejected(413, 'too_large', 'event exceeds the size limit')
        return envelope
    raise EventRejected(400, 'invalid_envelope', 'body must be a string or kvlist value')


def validate_record(record: LogRecord, max_event_bytes: int) -> ValidatedEvent:
    envelope = _record_envelope(record, max_event_bytes)
    event = validate_envelope(envelope)
    if record.event_name and record.event_name != event.event_name:
        raise EventRejected(422, 'event_name_mismatch', 'EventName does not match event_name')
    if record.time_unix_nano and (
        record.time_unix_nano // NANOS_PER_MILLI != event.occurred_at_unix_nano // NANOS_PER_MILLI
    ):
        raise EventRejected(422, 'timestamp_mismatch', 'Timestamp does not match occurred_at')
    return event


def decode_records(body: bytes, content_encoding: str | None, media_type: str, max_bytes: int) -> list[LogRecord]:
    request = parse_request(decompress(body, content_encoding, max_bytes), media_type)
    if len(request.resource_logs) > MAX_LOG_RECORDS:
        raise RequestTooLarge()
    records: list[LogRecord] = []
    scope_count = 0
    for resource_logs in request.resource_logs:
        scope_count += len(resource_logs.scope_logs)
        if scope_count > MAX_LOG_RECORDS:
            raise RequestTooLarge()
        for scope_logs in resource_logs.scope_logs:
            if len(records) + len(scope_logs.log_records) > MAX_LOG_RECORDS:
                raise RequestTooLarge()
            records.extend(scope_logs.log_records)
    return records


def build_response(rejected: int, error_message: str, media_type: str) -> bytes:
    response = ExportLogsServiceResponse()
    if rejected:
        response.partial_success.rejected_log_records = rejected
        response.partial_success.error_message = error_message
    if media_type == PROTOBUF:
        return response.SerializeToString()
    return json_format.MessageToJson(response, indent=None).encode('utf-8')
