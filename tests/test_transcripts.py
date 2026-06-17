import json
import logging
import pytest

from app.services.transcripts import TranscriptCollector


def _quinn_transcript_event(transcript: str) -> dict:
    return {"type": "conversation.item.input_audio_transcription.completed", "transcript": transcript}


def _sloane_transcript_event(transcript: str) -> dict:
    return {"type": "response.output_audio_transcript.done", "transcript": transcript}


def _tool_call_event(name: str = "lookup_pickup", arguments: str = '{"pkup_nbr": 1001}') -> dict:
    return {"type": "response.function_call_arguments.done", "name": name, "arguments": arguments}


# --- add_event ---

def test_add_event_quinn_transcript():
    collector = TranscriptCollector()
    collector.add_event(_quinn_transcript_event("What is the status of pickup 1001?"))
    assert len(collector._events) == 1
    assert collector._events[0]["speaker"] == "quinn"
    assert collector._events[0]["content"] == "What is the status of pickup 1001?"


def test_add_event_mae_transcript():
    collector = TranscriptCollector()
    collector.add_event(_sloane_transcript_event("Your pickup has been rolled to tomorrow."))
    assert len(collector._events) == 1
    assert collector._events[0]["speaker"] == "sloane"
    assert collector._events[0]["content"] == "Your pickup has been rolled to tomorrow."


def test_add_event_stores_tool_call():
    collector = TranscriptCollector()
    collector.add_event(_tool_call_event("lookup_pickup", '{"pkup_nbr": 1001}'))
    assert len(collector._events) == 1
    assert collector._events[0]["speaker"] == "sloane"
    assert collector._events[0]["content"]["function"] == "lookup_pickup"
    assert collector._events[0]["content"]["arguments"] == '{"pkup_nbr": 1001}'


def test_add_event_ignores_untracked_events():
    collector = TranscriptCollector()
    collector.add_event({"type": "session.updated"})
    collector.add_event({"type": "response.output_audio.delta", "delta": "abc"})
    collector.add_event({"type": "conversation.item.added"})
    assert len(collector._events) == 0


def test_add_event_preserves_order():
    collector = TranscriptCollector()
    collector.add_event(_quinn_transcript_event("first"))
    collector.add_event(_sloane_transcript_event("second"))
    collector.add_event(_tool_call_event())
    assert len(collector._events) == 3
    assert collector._events[0]["content"] == "first"
    assert collector._events[1]["content"] == "second"
    assert collector._events[2]["content"]["function"] == "lookup_pickup"


def test_add_event_each_has_timestamp():
    collector = TranscriptCollector()
    collector.add_event(_sloane_transcript_event("hello"))
    assert "timestamp" in collector._events[0]


# --- save ---

def test_save_creates_file(tmp_path, monkeypatch):
    # TranscriptCollector writes to a relative path; chdir prevents polluting the project tree.
    monkeypatch.chdir(tmp_path)
    collector = TranscriptCollector()
    collector.save("call-abc123")

    date_str = collector._start_time.strftime("%Y-%m-%d")
    path = tmp_path / "transcripts" / date_str / "call-abc123.json"
    assert path.exists()


def test_save_file_has_correct_structure(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # same reason as test_save_creates_file
    collector = TranscriptCollector()
    collector.add_event(_sloane_transcript_event("Sloane speaking."))
    collector.save("call-xyz")

    date_str = collector._start_time.strftime("%Y-%m-%d")
    data = json.loads((tmp_path / "transcripts" / date_str / "call-xyz.json").read_text())

    assert data["call_id"] == "call-xyz"
    assert "start_time" in data
    assert "end_time" in data
    assert isinstance(data["duration_seconds"], float)
    assert len(data["events"]) == 1
    assert data["events"][0]["content"] == "Sloane speaking."
    assert data["events"][0]["speaker"] == "sloane"


def test_save_empty_collector(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    collector = TranscriptCollector()
    collector.save("call-empty")

    date_str = collector._start_time.strftime("%Y-%m-%d")
    data = json.loads((tmp_path / "transcripts" / date_str / "call-empty.json").read_text())
    assert data["events"] == []


def test_save_multiple_events_in_order(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    collector = TranscriptCollector()
    collector.add_event(_quinn_transcript_event("hello quinn"))
    collector.add_event(_sloane_transcript_event("hello sloane"))
    collector.add_event(_tool_call_event())
    collector.save("call-multi")

    date_str = collector._start_time.strftime("%Y-%m-%d")
    data = json.loads((tmp_path / "transcripts" / date_str / "call-multi.json").read_text())
    assert len(data["events"]) == 3
    assert data["events"][0]["speaker"] == "quinn"
    assert data["events"][1]["speaker"] == "sloane"
    assert data["events"][2]["type"] == "response.function_call_arguments.done"


def test_save_failure_is_non_fatal(tmp_path, caplog):
    # Place a file at the transcript_dir path so mkdir raises — simulates a
    # permission error or read-only filesystem inside a container.
    bad_dir = tmp_path / "transcripts"
    bad_dir.write_text("not a directory")

    collector = TranscriptCollector(transcript_dir=str(bad_dir))
    with caplog.at_level(logging.WARNING, logger="app.services.transcripts"):
        collector.save("call-fail")  # must not raise

    assert any("Transcript save failed" in r.message for r in caplog.records)
