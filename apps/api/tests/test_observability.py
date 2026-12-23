import json
import logging

from dar_api.core import observability


def test_a_log_line_is_json_with_the_request_id() -> None:
    observability.request_id.set("abc123")
    record = logging.LogRecord(
        "dar.chat", logging.INFO, __file__, 1, "reply %s", ("ok",), None
    )
    line = json.loads(observability.JsonFormatter().format(record))
    assert line["request_id"] == "abc123"
    assert line["message"] == "reply ok"
