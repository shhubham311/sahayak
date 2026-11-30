"""The conversational agent: tools, grounding, safety and API fallback."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any

import pytest

import app.main as main
from app.agent import Agent
from app.agent_providers import (
    AgentLLMError,
    GeminiProvider,
    LLMReply,
    ToolCall,
    build_provider,
)
from app.config import Settings
from app.content import Content
from app.dialogue import DialogueEngine
from app.sessions import Session, SessionStore
from app.updates import CatalogUpdates


class ScriptedProvider:
    """A model stand-in that returns authored replies and records its calls."""

    name = "scripted"
    model = "scripted-1"

    def __init__(self, replies: list[Any]) -> None:
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []

    def chat(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> LLMReply:
        self.calls.append(
            {
                "system": system,
                "messages": [dict(item) for item in messages],
                "tools": [tool["name"] for tool in tools],
            }
        )
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def make_agent(
    settings: Settings,
    content: Content,
    store: SessionStore,
    updates: CatalogUpdates,
    engine: DialogueEngine,
):
    def _make(replies: list[Any], **overrides: Any) -> tuple[Agent, ScriptedProvider]:
        provider = ScriptedProvider(replies)
        agent = Agent(
            replace(settings, **overrides) if overrides else settings,
            content,
            store,
            updates,
            engine,
            provider=provider,
        )
        return agent, provider

    return _make


def new_session(engine: DialogueEngine, store: SessionStore) -> Session:
    created = engine.create(lang="en")
    session = store.get(created.session_id or "")
    assert session is not None
    return session


def test_gemini_is_the_only_model_provider() -> None:
    offline = Settings(gemini_api_key="", agent_enabled=True)

    assert offline.agent_provider_name == "gemini"
    assert offline.agent_configured is False
    assert build_provider(offline) is None

    online = Settings(gemini_api_key="test-key", agent_enabled=True)
    provider = build_provider(online)

    assert isinstance(provider, GeminiProvider)
    assert provider.model == online.gemini_model


def test_agent_saves_facts_then_uses_rules_for_matches(
    make_agent, engine: DialogueEngine, store: SessionStore
) -> None:
    agent, provider = make_agent(
        [
            LLMReply(
                tool_calls=[
                    ToolCall(
                        "update_profile",
                        {
                            "updates": {
                                "name": "Sunita Devi",
                                "age": 38,
                                "state": "Bihar",
                                "work_type": "farmer",
                                "income": 6000,
                                "family_size": 4,
                                "gender": "female",
                                "has_aadhaar": True,
                                "has_bank": True,
                                "has_ration": True,
                            }
                        },
                    ),
                    ToolCall("find_schemes", {"limit": 3}),
                ]
            ),
            LLMReply(text="You may qualify for PM Kisan. Should I read the documents?"),
        ]
    )
    session = new_session(engine, store)

    result = asyncio.run(
        agent.respond(session, "I am Sunita from Bihar, I farm and earn six thousand.")
    )

    assert result.say.startswith("You may qualify")
    assert session.profile["state"] == "BR"
    assert session.profile["work_type"] == "farmer"
    assert session.state == "MATCH"
    assert session.matches
    # The model saw real tool output before it wrote the reply.
    assert provider.calls[0]["tools"][:2] == ["update_profile", "find_schemes"]
    assert any(
        item.get("role") == "tool" and item.get("name") == "find_schemes"
        for item in provider.calls[1]["messages"]
    )


def test_agent_ui_language_follows_and_keeps_the_spoken_language(
    make_agent, engine: DialogueEngine, store: SessionStore
) -> None:
    agent, _provider = make_agent(
        [
            LLMReply(text="पेंशन के लिए कई योजनाएँ हैं। आपकी उम्र क्या है?"),
            LLMReply(text="There are pension schemes. How old are you?"),
            LLMReply(text="पेंशन के लिए कई योजनाएँ हैं। आपकी उम्र क्या है?"),
        ]
    )
    session = new_session(engine, store)

    hindi = asyncio.run(agent.respond(session, "मुझे पेंशन चाहिए"))
    assert hindi.ui["lang"] == "hi"
    assert session.lang == "hi"

    english = asyncio.run(agent.respond(session, "I need a pension"))
    assert english.ui["lang"] == "en"
    assert session.lang == "en"

    hindi_again = asyncio.run(agent.respond(session, "मुझे पेंशन चाहिए"))
    assert hindi_again.ui["lang"] == "hi"
    assert session.lang == "hi"


def test_agent_fills_form_and_masks_sensitive_answers(
    make_agent, engine: DialogueEngine, store: SessionStore
) -> None:
    agent, _provider = make_agent(
        [
            LLMReply(
                tool_calls=[
                    ToolCall("choose_scheme", {"scheme": "eshram"}),
                    ToolCall("start_form", {}),
                    ToolCall(
                        "save_answer", {"field": "full_name", "value": "Sunita Devi"}
                    ),
                    ToolCall(
                        "save_answer",
                        {"field": "aadhaar", "value": "1234 5678 9012"},
                    ),
                ]
            ),
            LLMReply(text="Your name and Aadhaar are saved. What is your age?"),
        ]
    )
    session = new_session(engine, store)

    result = asyncio.run(agent.respond(session, "Fill the e-Shram form for me."))

    assert session.state == "FILL"
    assert session.form_id == "eshram"
    assert session.answers["full_name"] == "Sunita Devi"
    assert session.answers["aadhaar"] == "123456789012"
    assert "1234" not in result.say
    form = engine.form_state(session)
    aadhaar = next(item for item in form["fields"] if item["key"] == "aadhaar")
    assert aadhaar["filled"] is True
    assert "123456789012" not in aadhaar["value"]


def test_agent_can_read_photo_labels_without_written_values(
    make_agent, engine: DialogueEngine, store: SessionStore
) -> None:
    agent, _provider = make_agent([])
    session = new_session(engine, store)
    session.form_analysis = {
        "title": "PM Kisan Samman Nidhi",
        "summary": "A farmer registration form.",
        "notes": "",
        "fields": [
            {"label": "Aadhaar Number", "plain": "Aadhaar number", "filled": True},
            {"label": "Bank Account", "plain": "Bank account", "filled": False},
        ],
    }

    payload = agent._tool_read_form_photo(session, {})

    assert payload["ok"] is True
    assert payload["total"] == 2
    assert payload["filled"] == 1
    for item in payload["fields"]:
        assert "value" not in item
        assert "1234" not in str(item)


def test_scan_reply_uses_only_photo_fields(
    make_agent, engine: DialogueEngine, store: SessionStore
) -> None:
    agent, provider = make_agent([])
    session = new_session(engine, store)
    analysis = {
        "title": "PM Kisan Samman Nidhi",
        "summary": "Farmer registration form",
        "fields": [
            {
                "label": "Farmer Name",
                "plain": "The farmer's name",
                "expected": "The farmer's name as printed on their ID",
                "filled": False,
            },
            {
                "label": "Aadhaar Number",
                "plain": "Aadhaar number",
                "expected": "The 12-digit Aadhaar number",
                "filled": True,
            },
        ],
    }

    result = asyncio.run(agent.respond_to_scan(session, analysis))

    assert session.state == "FILL"
    assert session.form_id == "photo"
    assert session.selected_scheme is None
    assert session.form_analysis == analysis
    assert "Farmer Name" in result.say
    assert "The farmer's name" in result.say
    assert "Aadhaar" not in result.say
    assert session.form_fields == ["photo_1", "photo_2"]
    assert session.answers == {}
    assert result.ui["form"]["source"] == "scan"
    assert result.ui["form"]["read_only"] is True
    assert result.ui["form"]["current"]["expected"] == "The farmer's name as printed on their ID"
    assert provider.calls == [], "the scan reply must be grounded in OCR, not generated"


def test_bank_rating_photo_does_not_become_a_scheme_form(
    make_agent, engine: DialogueEngine, store: SessionStore
) -> None:
    agent, _provider = make_agent([])
    session = new_session(engine, store)
    analysis = {
        "title": "Bank Rating Form",
        "form_type": "rating",
        "service": "Bank service",
        "summary": "Rate the bank service.",
        "notes": "",
        "fields": [
            {"label": "Branch name", "plain": "Branch", "filled": False},
            {"label": "Customer rating", "plain": "Rating", "filled": False},
        ],
    }

    result = asyncio.run(agent.respond_to_scan(session, analysis))

    assert session.state == "FILL"
    assert session.form_id == "photo"
    assert session.selected_scheme is None
    assert "Aadhaar" not in result.say
    assert "Jan Dhan" not in result.say
    assert "Branch name" in result.say
    assert result.ui["form"]["title"] == "Bank Rating Form"
    assert result.ui["form"]["ocr"]["form_type"] == "rating"


def _rating_photo_analysis() -> dict[str, Any]:
    return {
        "title": "Bank Service Rating Form",
        "form_type": "rating",
        "service": "Customer Service",
        "summary": "This form asks you to rate the bank service.",
        "notes": "Please rate only the service you used today.",
        "fields": [
            {
                "label": "Branch name",
                "plain": "The name of your bank branch",
                "expected": "The branch name written on your passbook",
                "filled": False,
            },
            {
                "label": "Staff behaviour rating",
                "plain": "How the staff treated you",
                "expected": "A number from one to five",
                "filled": False,
            },
        ],
    }


def test_photo_guide_explains_lines_without_collecting_answers(
    make_agent, engine: DialogueEngine, store: SessionStore
) -> None:
    agent, provider = make_agent([])
    session = new_session(engine, store)
    engine.photo_scan_result(session, _rating_photo_analysis())

    first = engine.handle(session, "next")

    assert session.field_index == 1
    assert "Staff behaviour rating" in first.say
    assert "A number from one to five" in first.say
    assert session.answers == {}

    answer_attempt = engine.handle(session, "Kothrud branch")

    assert session.answers == {}
    assert engine.content.t("en", "photo_guide_not_saved") in answer_attempt.say
    assert "Staff behaviour rating" in answer_attempt.say

    explained = engine.handle(session, "meaning")

    assert "How the staff treated you" in explained.say
    assert session.answers == {}

    back = engine.handle(session, "back")

    assert session.field_index == 0
    assert "Branch name" in back.say
    assert session.answers == {}
    assert provider.calls == []


def test_wake_repeat_action_reads_only_the_current_photo_line(
    make_agent, engine: DialogueEngine, store: SessionStore
) -> None:
    _agent, _provider = make_agent([])
    session = new_session(engine, store)
    engine.photo_scan_result(session, _rating_photo_analysis())

    repeated = engine.handle(session, "", action={"type": "repeat"})

    assert engine.content.t("en", "photo_guide_not_saved") not in repeated.say
    assert "Branch name" in repeated.say
    assert session.field_index == 0
    assert session.answers == {}


def test_photo_guide_scaffolding_follows_language_switch(
    make_agent, engine: DialogueEngine, store: SessionStore
) -> None:
    agent, provider = make_agent([])
    session = new_session(engine, store)
    engine.photo_scan_result(session, _rating_photo_analysis())

    switched = engine.handle(session, "speak Hindi")
    explained = engine.handle(session, "meaning")

    assert switched.lang == "hi"
    assert "इस पंक्ति में लिखा है" in explained.say
    assert "यहाँ" in explained.say
    assert session.answers == {}
    assert provider.calls == []


def test_agent_never_writes_a_photo_guide_turn(
    make_agent, engine: DialogueEngine, store: SessionStore
) -> None:
    agent, provider = make_agent([])
    session = new_session(engine, store)
    engine.photo_scan_result(session, _rating_photo_analysis())

    result = asyncio.run(agent.respond(session, "next"))

    assert "Staff behaviour rating" in result.say
    assert result.ui["form"]["read_only"] is True
    assert session.answers == {}
    assert provider.calls == []


def test_photo_guide_rejects_saving_and_review_tools(
    make_agent, engine: DialogueEngine, store: SessionStore
) -> None:
    agent, _provider = make_agent([])
    session = new_session(engine, store)
    engine.photo_scan_result(session, _rating_photo_analysis())

    saved = agent._tool_save_answer(session, {"field": "photo_1", "value": "Kothrud"})
    reviewed = agent._tool_review_form(session, {})

    assert saved["error"] == "photo_guide_read_only"
    assert reviewed["read_only"] is True
    assert session.answers == {}


def test_tool_budget_forces_a_spoken_answer(
    make_agent, engine: DialogueEngine, store: SessionStore
) -> None:
    agent, provider = make_agent(
        [
            LLMReply(tool_calls=[ToolCall("get_form", {})]),
            LLMReply(tool_calls=[ToolCall("get_form", {})]),
            LLMReply(text="Let us start with your name."),
        ],
        agent_max_tool_rounds=2,
    )
    session = new_session(engine, store)

    result = asyncio.run(agent.respond(session, "Hello"))

    assert result.say == "Let us start with your name."
    assert provider.calls[-1]["tools"] == []


def test_model_failure_is_visible_to_the_api_for_fallback(
    make_agent, engine: DialogueEngine, store: SessionStore
) -> None:
    agent, _provider = make_agent([AgentLLMError("agent_timeout")])
    session = new_session(engine, store)

    with pytest.raises(AgentLLMError):
        asyncio.run(agent.respond(session, "Hello"))


def test_api_uses_the_agent_and_falls_back_cleanly(
    api_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    class WorkingAgent:
        configured = True
        provider_name = "fake"
        model = "fake-1"

        def __init__(self) -> None:
            self.seen: list[str] = []

        async def respond(self, session, text):
            self.seen.append(text)
            return main.engine.compose(session, "I can help with that.", prompt="")

    working = WorkingAgent()
    monkeypatch.setattr(main, "agent", working)
    session_id = api_client.post("/api/sessions", json={}).json()["session_id"]

    response = api_client.post(
        f"/api/sessions/{session_id}/turn", json={"text": "I need a pension"}
    )

    assert response.status_code == 200
    assert response.json()["say"] == "I can help with that."
    assert working.seen == ["I need a pension"]
    assert api_client.get("/api/capabilities").json()["agent"]["provider"] == "fake"

    class BrokenAgent(WorkingAgent):
        async def respond(self, session, text):
            raise AgentLLMError("agent_request_failed")

    monkeypatch.setattr(main, "agent", BrokenAgent())
    fallback = api_client.post(
        f"/api/sessions/{session_id}/turn", json={"text": "namaste"}
    )
    assert fallback.status_code == 200
    assert fallback.json()["say"]


def test_agent_is_reported_off_when_not_configured(api_client) -> None:
    capabilities = api_client.get("/api/capabilities").json()["agent"]
    assert capabilities == {
        "configured": False,
        "provider": "off",
        "model": "",
        "tools": 0,
        "status": "not_configured",
    }
