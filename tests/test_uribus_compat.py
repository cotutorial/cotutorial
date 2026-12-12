from __future__ import annotations

from cotutorial.uribus_compat import (
    SHARED_BUILDER,
    SHARED_COMPONENTS,
    _fallback_build_record,
    build_cotutorial_record,
    clean_segment,
    format_us,
    normalize_ref,
    now_us,
    parse_uri_parts,
    time_path,
)


def test_compat_time_and_uri_helpers():
    assert isinstance(SHARED_COMPONENTS, bool)
    assert format_us(0) == "1970-01-01T00:00:00Z"
    assert time_path(1_700_000_000_123_456) == "t/2023/11/14/22/13/20.123456"
    assert abs(now_us() - int(__import__("time").time() * 1_000_000)) < 5_000_000
    parsed = parse_uri_parts("proc://Example/Step One/Run?x=1")
    assert parsed["op_path"] == "op/proc/example/step-one/run"
    assert parsed["params"] == {"x": "1"}
    assert clean_segment(" A/B C ") == "a-b-c"


def test_compat_normalize_ref_matches_builder_shape():
    assert normalize_ref("urn:test:x", planned=True) == {
        "urn": "urn:test:x",
        "role": "primary",
        "digest": None,
        "sensitivity": "internal",
        "planned": True,
    }
    assert normalize_ref({"urn": "urn:test:y", "role": "input", "sensitivity": "internal"}, planned=False)["role"] == "input"


def test_shared_and_fallback_record_builders_match():
    cases = [
        dict(kind="log", status="succeeded"),
        dict(kind="log", status="started"),
        dict(kind="intent", status="planned"),
        dict(kind="template", status="active"),
        dict(kind="trigger", status="fired"),
        dict(kind="sensor", status="ok"),
        dict(kind="log", status="failed", stage="in_flight", log_type="lifecycle"),
    ]
    for index, case in enumerate(cases):
        options = dict(
            uri=f"proc://svc/process/action-{index}",
            summary="sensitive value" if index == 0 else f"summary-{index}",
            source="cotutorial",
            inputs=["urn:test:in"],
            outputs=[{"urn": "urn:test:out", "role": "primary"}],
            run_id="run-1",
            parent_run_id="run-parent",
            causation_id="evt-root",
            metadata={"step_id": f"s{index}", "note": "sensitive value"},
            actor="cotutorial",
            at_us=1_700_000_000_000_000 + index,
            redact=lambda value: value.replace("sensitive value", "[redacted]"),
            **case,
        )
        expected = _fallback_build_record(**options)
        actual = build_cotutorial_record(**options)
        assert actual == expected, (case, SHARED_BUILDER)
