"""The batch path of the language model (5 December 2026: accuracy first, half price, time does not matter). A stand-in
for the API is used; nothing here calls a real model."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app import config, llm


class FakeBatches:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.polls = 0

    def create(self, requests: list[dict[str, Any]]) -> Any:
        self.sent = requests
        return SimpleNamespace(id="b1", processing_status="in_progress", request_counts=SimpleNamespace(succeeded=0, errored=0, canceled=0, expired=0))

    def retrieve(self, batch_id: str) -> Any:
        self.polls += 1
        return SimpleNamespace(id=batch_id, processing_status="ended", request_counts=SimpleNamespace(succeeded=2, errored=1, canceled=0, expired=0))

    def results(self, batch_id: str) -> Any:
        usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=900, cache_creation_input_tokens=0)
        ok = SimpleNamespace(type="succeeded", message=SimpleNamespace(usage=usage, stop_reason="end_turn", content=[SimpleNamespace(type="text", text='{"ok": "r0"}')]))
        declined = SimpleNamespace(type="succeeded", message=SimpleNamespace(usage=usage, stop_reason="refusal", content=[]))
        failed = SimpleNamespace(type="errored", error=SimpleNamespace(error=SimpleNamespace(type="api_error", message="overloaded")))
        return [SimpleNamespace(custom_id="r2", result=failed), SimpleNamespace(custom_id="r0", result=ok), SimpleNamespace(custom_id="r1", result=declined)]


def test_calls_go_as_one_batch_with_the_cache_mark_and_what_the_batch_could_not_do_is_retried_live(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALIP_LLM_USE_BATCH", "true")
    config.get_settings.cache_clear()
    batches = FakeBatches()
    monkeypatch.setattr(llm, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(batches=batches)))
    monkeypatch.setattr(llm, "BATCH_POLL_SECONDS", 0)
    live: list[str] = []

    def live_call(content: Any, schema: Any, **kw: Any) -> llm.LLMResult:
        live.append(content[0]["text"])
        return llm.LLMResult({"ok": "live"}, "claude-test-double", 1, 1, "end_turn")

    monkeypatch.setattr(llm, "complete_json", live_call)
    schema = {"type": "object"}
    calls = [{"content": [{"type": "text", "text": f"pages {i}"}], "schema": schema, "effort": "high", "max_tokens": 64000, "stable": "the same instructions"}
             for i in range(3)]
    got = llm.complete_many(calls)
    # one batch, answers back in the order asked, the stable part first and marked for the cache, the effort as set
    assert len(batches.sent) == 3 and [r["custom_id"] for r in batches.sent] == ["r0", "r1", "r2"]
    first = batches.sent[0]["params"]
    assert first["messages"][0]["content"][0] == {"type": "text", "text": "the same instructions", "cache_control": {"type": "ephemeral"}}
    assert first["output_config"]["effort"] == "high" and first["max_tokens"] == 64000 and "fallbacks" not in first
    assert got[0].data == {"ok": "r0"} and got[0].cache_read_tokens == 900
    # the one the model declined and the one the server failed are sent again live (where the fallback model is available)
    assert live == ["pages 1", "pages 2"] and got[1].data == {"ok": "live"} and got[2].data == {"ok": "live"}
    config.get_settings.cache_clear()
