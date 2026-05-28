from services.spectrum_time import (
    _format_duration_seconds,
    _normalize_duration_str,
    _normalize_time_str,
    _seconds_since,
    _time_str_since,
    _timestep_str_to_sec,
)


def test_time_string_normalization_and_relative_seconds():
    start = _normalize_time_str("2026-05-24T12:30:00")
    stop = _normalize_time_str("2026/05/24 12:31:05")

    assert start == "2026/05/24 12:30:00"
    assert stop == "2026/05/24 12:31:05"
    assert _seconds_since(start, stop) == 65.0
    assert _time_str_since(start, 65) == stop


def test_duration_parsing_and_formatting():
    assert _timestep_str_to_sec("01:02:03") == 3723.0
    assert _timestep_str_to_sec("PT1H2M3S") == 3723.0
    assert _format_duration_seconds(3723.4) == "01:02:03"
    assert _normalize_duration_str("62") == "00:01:02"
