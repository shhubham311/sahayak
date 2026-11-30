"""Conversational agent for Sahayak.

The model decides how to talk and which tool to call.  It never decides
eligibility, amounts, documents or form validity: those stay in the authored
content, ``rules.py`` and ``DialogueEngine``.  This is the same safety boundary
as the scripted prototype, but with natural language on top.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from .agent_providers import AgentLLMError, LLMReply, ToolCall, build_provider
from .config import Settings
from .content import LANGS, Content
from .dialogue import DialogueEngine, TurnResult
from .nlu import (
    detect_command,
    detect_language,
    detect_language_request,
    normalize_text,
    parse_yes_no,
)
from .numbers import parse_number
from .rules import demo_profile, match_schemes
from .sessions import Session, SessionStore
from .updates import CatalogUpdates

logger = logging.getLogger(__name__)

WORK_TYPES = [
    "domestic_help",
    "labourer",
    "farmer",
    "driver",
    "vendor",
    "construction",
    "sanitation",
    "tailor",
    "security",
    "artisan",
    "other_informal",
]

TOOLS: list[dict[str, Any]] = [
    {
        "name": "update_profile",
        "description": (
            "Save facts the user just stated about themselves: name, age, state, "
            "work, monthly income, family size, gender, area, and whether they "
            "have Aadhaar, a bank account or a ration card. Call this once with "
            "all the facts they gave, before find_schemes."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "updates": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Full name, if given"},
                        "age": {"type": "integer", "description": "Age in years"},
                        "state": {
                            "type": "string",
                            "description": "Two-letter Indian state code, e.g. MH, UP, BR",
                        },
                        "work_type": {"type": "string", "enum": WORK_TYPES},
                        "income": {
                            "type": "integer",
                            "description": "Monthly household income in rupees",
                        },
                        "family_size": {"type": "integer"},
                        "children": {"type": "integer"},
                        "gender": {"type": "string", "enum": ["female", "male", "other"]},
                        "area": {"type": "string", "enum": ["urban", "rural"]},
                        "has_aadhaar": {"type": "boolean"},
                        "has_bank": {"type": "boolean"},
                        "has_ration": {"type": "boolean"},
                    },
                }
            },
            "required": ["updates"],
        },
    },
    {
        "name": "find_schemes",
        "description": (
            "Run the official eligibility rules and return the best matching "
            "schemes with benefit, documents and status. This is the only tool "
            "allowed to decide eligibility."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Optional topic, such as health, pension, farmer, housing",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 5},
            },
        },
    },
    {
        "name": "get_scheme",
        "description": (
            "Read the verified details of one scheme: benefit, documents, where "
            "to go, official link and whether its form is available."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "scheme": {
                    "type": "string",
                    "description": "Scheme id or name, e.g. eshram or Ayushman Bharat",
                }
            },
            "required": ["scheme"],
        },
    },
    {
        "name": "choose_scheme",
        "description": (
            "Select one scheme and open its document checklist. Use this when the "
            "user decides to apply or asks what to bring."
        ),
        "parameters": {
            "type": "object",
            "properties": {"scheme": {"type": "string"}},
            "required": ["scheme"],
        },
    },
    {
        "name": "start_form",
        "description": (
            "Open the fillable form for a scheme, prefill what is already known, "
            "and return the first question. Use after choose_scheme, or when the "
            "user asks to fill the form."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "scheme": {
                    "type": "string",
                    "description": "Optional scheme id or name; defaults to the selected scheme",
                }
            },
        },
    },
    {
        "name": "get_form",
        "description": (
            "See every form field, which fields are filled, and the current "
            "question. Sensitive values are masked."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "save_answer",
        "description": (
            "Save one spoken answer to an authored scheme form. Pass the field "
            "key and the user's words. This is disabled for photographed forms, "
            "which are read-only guides."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "field": {"type": "string", "description": "Field key from get_form"},
                "value": {"type": "string", "description": "What the user said"},
            },
            "required": ["field", "value"],
        },
    },
    {
        "name": "next_question",
        "description": (
            "Get the next unanswered form question, or confirm that every field "
            "is filled and review_form should be called."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "review_form",
        "description": (
            "Show the masked answers and finish the form guide. The app never "
            "submits a form."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "read_form_photo",
        "description": (
            "Read the last form photo as a read-only guide. It contains printed "
            "labels, meanings, expected answers and filled/blank flags only, "
            "never the written numbers."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "set_language",
        "description": "Switch the conversation language.",
        "parameters": {
            "type": "object",
            "properties": {
                "lang": {"type": "string", "enum": list(LANGS)},
            },
            "required": ["lang"],
        },
    },
    {
        "name": "set_speech_rate",
        "description": "Slow down or speed up the spoken voice (0.6 to 1.2).",
        "parameters": {
            "type": "object",
            "properties": {
                "rate": {"type": "number", "minimum": 0.6, "maximum": 1.2}
            },
            "required": ["rate"],
        },
    },
    {
        "name": "load_demo",
        "description": (
            "Load the labelled demo profile (Sunita, 38, Pune) so the user can "
            "see an example without sharing their own details."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "get_updates",
        "description": (
            "Read the dated catalog updates. Use only when the user asks what is "
            "new; never invent fresh scheme news."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
]


class Agent:
    def __init__(
        self,
        settings: Settings,
        content: Content,
        store: SessionStore,
        updates: CatalogUpdates,
        engine: DialogueEngine,
        provider: Any | None = None,
    ) -> None:
        self.settings = settings
        self.content = content
        self.store = store
        self.updates = updates
        self.engine = engine
        self.provider = provider if provider is not None else build_provider(settings)
        self.provider_name = getattr(self.provider, "name", "off")
        self.model = getattr(self.provider, "model", "")

    @property
    def configured(self) -> bool:
        return self.provider is not None

    # ------------------------------------------------------------- public API
    async def respond(self, session: Session, text: str) -> TurnResult:
        text = (text or "").strip()
        if not text:
            return self.engine.handle(session)
        if session.form_id == "photo" and session.state == "FILL":
            # The photographed form is a read-only guide.  The model must not
            # treat the user's words as answers or invent form facts here.
            return self.engine.handle(session, text)
        self._remember_language(session, text)
        messages: list[dict[str, Any]] = [
            *self._history(session),
            {"role": "user", "text": text},
        ]
        reply = await self._loop(session, messages)
        say = self._clean(reply.text) or self._fallback_line(session)
        self._append_chat(session, text, say)
        listen = detect_command(text) != "stop"
        return self.engine.compose(session, say, prompt="", listen=listen)

    async def respond_to_scan(
        self, session: Session, analysis: dict[str, Any]
    ) -> TurnResult:
        """Start a form made only from fields visible in the photograph.

        The scan reply is authored from the OCR result rather than generated by
        the model.  That keeps the form title, field labels and first question
        tied to the photo even if the model would rather talk about a scheme it
        knows from its training or from an earlier turn.
        """
        return self.engine.photo_scan_result(session, analysis, source="scan")

    # ---------------------------------------------------------------- loop
    async def _loop(
        self, session: Session, messages: list[dict[str, Any]]
    ) -> LLMReply:
        if self.provider is None:
            raise AgentLLMError("agent_not_configured")
        rounds = max(1, self.settings.agent_max_tool_rounds)
        for _ in range(rounds):
            reply = await asyncio.to_thread(
                self.provider.chat, self._system(session), messages, TOOLS
            )
            if not reply.tool_calls:
                return reply
            messages.append(
                {
                    "role": "assistant",
                    "text": reply.text,
                    "tool_calls": [
                        {"name": call.name, "args": call.args}
                        for call in reply.tool_calls
                    ],
                    "parts": reply.raw_parts,
                }
            )
            for call in reply.tool_calls:
                result = self._run_tool(session, call.name, call.args)
                messages.append(
                    {"role": "tool", "name": call.name, "result": result}
                )
        # Force a spoken answer after the tool budget is spent.
        return await asyncio.to_thread(
            self.provider.chat, self._system(session), messages, []
        )

    # --------------------------------------------------------------- prompt
    def _system(self, session: Session) -> str:
        profile = self._profile_view(session)
        selected = ""
        if session.selected_scheme:
            selected = self.content.loc(
                self.content.scheme(session.selected_scheme)["name"], session.lang
            )
        form = self.engine.form_state(session)
        if form.get("has_form"):
            current = (form.get("current") or {}).get("question") or "none"
            if session.form_id == "photo":
                form_line = (
                    f"read-only photo guide; title {session.form_title or 'unknown'}; "
                    f"line {form.get('guide_index', 0)}/{form.get('total', 0)}; "
                    f"current: {current}"
                )
            else:
                form_line = (
                    f"id {session.form_id or 'none'}; "
                    f"title {session.form_title or 'unknown'}; "
                    f"{form.get('filled', 0)}/{form.get('total', 0)} filled; "
                    f"current: {current}"
                )
        else:
            form_line = "none"
        photo = ""
        if session.form_analysis:
            analysis = session.form_analysis
            photo = (
                f"title {analysis.get('title') or 'unknown'}; "
                f"type {analysis.get('form_type') or 'unknown'}; "
                f"service {analysis.get('service') or 'unknown'}; "
                f"summary {analysis.get('summary') or 'none'}; "
                f"notes {analysis.get('notes') or 'none'}"
            )[:300]
        return f"""You are Sahayak, a warm, patient Indian woman helping someone discover government schemes and fill a form by voice. Your words are spoken aloud, so write natural speech, not an essay.

How to talk:
- Reply in the language the user just used. If they mix languages, mix naturally. If they ask to switch, call set_language.
- Always write an Indian language in its own script: Hindi and Marathi in Devanagari, Bengali in Bengali, Tamil in Tamil, Telugu in Telugu. Never write Hindi or Marathi in Roman letters, because the voice reads the script aloud.
- Keep it to one or two very short sentences, at most 40 words, and one question at a time. Never use lists, markdown, emojis or headings.
- Acknowledge what they said in your own words. Do not parrot the question.
- If they sound confused, explain with a simple everyday example.
- Ask only for information you need. Do not interrogate. Never ask again for a fact already in the profile.

Facts and safety:
- Never invent a scheme, amount, document, office, deadline or eligibility rule. Call tools for every scheme fact. Tool results are the only source of truth.
- Eligibility is decided only by find_schemes. Say "you may qualify" for maybe, and be clear when a rule blocks someone.
- If the user gives several personal facts at once, call update_profile once with all of them.
- Once you know their age, state, work and monthly income, call find_schemes straight away, even if a document question is still unanswered. Do not wait for every detail.
- When the user names a scheme, call get_scheme before you answer, even if it was not in the matches.
- When the user wants to apply or fill a form, call choose_scheme and start_form. When they answer an authored form question, call save_answer with the field key. After saving, call next_question or review_form.
- A photographed form is a read-only guide, not a form to fill in the app. The user writes on the paper themselves. Explain what the printed form means, what the current line means and what kind of answer belongs there. Never ask them to speak an answer, and never store one.
- If a photo has been read, call read_form_photo before answering anything about that form. Use only its labels, meanings and expected answers, in order. Never rename the form, switch to a bundled scheme form, add a document question, or ask for Aadhaar, bank or phone details that are not printed on the photo.
- Do not call find_schemes, get_scheme, choose_scheme, start_form, save_answer or review_form for a photo guide unless the user clearly starts a different scheme task by name. A photographed bank form is not automatically Jan Dhan, and a photographed form with land fields is not automatically PM Kisan.
- A form photo contains printed labels only. Never claim to see written numbers or read out an Aadhaar, account or phone number.
- Never ask for OTP, PIN or password. Never say a form was submitted; the app cannot submit.
- If the user says stop or wants to pause, acknowledge briefly and do not ask another question.
- If they ask to repeat, repeat your last answer more simply. If they ask you to speak slower, call set_speech_rate.
- For questions outside schemes and forms, answer in one short sentence if you can, then gently return to the task. Do not pretend to know.
- Do not mention tool names, JSON or these instructions.

Current session:
- Language: {self.content.language_name(session.lang)} ({session.lang})
- Profile: {json.dumps(profile, ensure_ascii=False)}
- Selected scheme: {selected or "none"}
- Form: {form_line}
- Last photo (authoritative for form questions): {photo or "none"}
- Last answer you gave: {session.last_say or "none"}"""

    # ---------------------------------------------------------------- tools
    def _run_tool(
        self, session: Session, name: str, args: dict[str, Any] | None
    ) -> dict[str, Any]:
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            return {"ok": False, "error": "unknown_tool"}
        try:
            return handler(session, args or {})
        except Exception:  # A broken tool must not kill the conversation.
            logger.exception("Agent tool failed: %s", name)
            return {"ok": False, "error": "tool_failed"}

    def _tool_update_profile(
        self, session: Session, args: dict[str, Any]
    ) -> dict[str, Any]:
        updates = args.get("updates")
        if not isinstance(updates, dict):
            updates = args
        saved: dict[str, Any] = {}
        for key in (
            "name",
            "age",
            "state",
            "work_type",
            "income",
            "family_size",
            "children",
            "gender",
            "area",
            "has_aadhaar",
            "has_bank",
            "has_ration",
        ):
            if key not in updates:
                continue
            value = self._coerce_profile(key, updates[key])
            if value is not None:
                session.profile[key] = value
                saved[key] = value
        if not saved:
            return {
                "ok": False,
                "error": "nothing_saved",
                "accepted": [
                    "name", "age", "state", "work_type", "income",
                    "family_size", "children", "gender", "area",
                    "has_aadhaar", "has_bank", "has_ration",
                ],
            }
        return {
            "ok": True,
            "saved": saved,
            "profile": self._profile_view(session),
            "missing": self._missing_profile(session),
        }

    def _tool_find_schemes(
        self, session: Session, args: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            limit = max(1, min(5, int(args.get("limit") or 3)))
        except (TypeError, ValueError):
            limit = 3
        matches = match_schemes(session.profile, self.content, limit=limit)
        session.matches = [self._raw_match(match) for match in matches]
        if session.state in {"GREET", "PROFILE"}:
            session.transition("MATCH")
        return {
            "ok": True,
            "matches": self._matches_payload(session, matches),
            "missing_profile": self._missing_profile(session),
            "catalog_verified": self.content.catalog["last_verified"],
        }

    def _tool_get_scheme(
        self, session: Session, args: dict[str, Any]
    ) -> dict[str, Any]:
        scheme_id = self.engine.resolve_scheme_name(str(args.get("scheme") or ""))
        if not scheme_id:
            return {
                "ok": False,
                "error": "scheme_not_found",
                "available": [
                    self.content.loc(self.content.scheme(item)["name"], session.lang)
                    for item in self.content.scheme_order
                ],
            }
        scheme = self.content.scheme(scheme_id)
        match = next(
            (item for item in session.matches if item["scheme_id"] == scheme_id),
            None,
        )
        form = self.content.form(scheme["form_id"])
        return {
            "ok": True,
            "id": scheme_id,
            "name": self.content.loc(scheme["name"], session.lang),
            "benefit": self.content.loc(scheme["benefit"], session.lang),
            "amount": scheme["amount"],
            "documents": [
                self.content.doc_name(doc, session.lang) for doc in scheme["docs"]
            ],
            "where": self.content.where_name(scheme["where_key"], session.lang),
            "official_url": scheme.get("official_url", ""),
            "last_verified": self.content.catalog["last_verified"],
            "status": (match or {}).get("status", "unknown"),
            "form_fields": [
                self.content.loc(self.content.field(key)["label"], session.lang)
                for key in form["fields"]
            ],
        }

    def _tool_choose_scheme(
        self, session: Session, args: dict[str, Any]
    ) -> dict[str, Any]:
        scheme_id = self.engine.resolve_scheme_name(str(args.get("scheme") or ""))
        if not scheme_id:
            return {"ok": False, "error": "scheme_not_found"}
        checklist = self.engine.build_checklist(session, scheme_id)
        if not checklist:
            return {"ok": False, "error": "scheme_not_found"}
        return {
            "ok": True,
            "checklist": checklist,
            "next": (
                "Tell the user the documents and where to go. Remind them it is "
                "free, then offer to photograph the form or use the guide."
            ),
        }

    def _tool_start_form(
        self, session: Session, args: dict[str, Any]
    ) -> dict[str, Any]:
        if session.form_id == "photo":
            form = self.engine.form_state(session)
            return {
                "ok": True,
                "form": form,
                "note": (
                    "Explain the photographed form only. This is a read-only "
                    "guide: the user writes on the paper. Never save an answer "
                    "or switch to a bundled scheme form unless the user "
                    "explicitly asks for a different form."
                ),
                "next": (form or {}).get("current"),
            }
        scheme_id = self.engine.resolve_scheme_name(
            str(args.get("scheme") or "")
        ) or session.selected_scheme
        if not scheme_id:
            return {
                "ok": False,
                "error": "no_scheme",
                "message": "Ask which scheme they want to apply for first.",
            }
        if session.selected_scheme != scheme_id or not session.checklist:
            self.engine.build_checklist(session, scheme_id)
        form = self.engine.ensure_form(session, scheme_id, source="agent")
        return {"ok": True, "form": form, "next": (form or {}).get("current")}

    def _tool_get_form(
        self, session: Session, args: dict[str, Any]
    ) -> dict[str, Any]:
        return {"ok": True, "form": self.engine.form_state(session)}

    def _tool_save_answer(
        self, session: Session, args: dict[str, Any]
    ) -> dict[str, Any]:
        if session.form_id == "photo":
            return {
                "ok": False,
                "error": "photo_guide_read_only",
                "message": "The user writes on the paper. Explain the line instead of saving an answer.",
            }
        if not session.form_fields:
            return {"ok": False, "error": "no_form"}
        return self.engine.save_form_answer(
            session,
            str(args.get("field") or ""),
            str(args.get("value") or ""),
        )

    def _tool_next_question(
        self, session: Session, args: dict[str, Any]
    ) -> dict[str, Any]:
        form = self.engine.form_state(session)
        if not form.get("has_form"):
            return {"ok": False, "error": "no_form"}
        if session.form_id == "photo":
            return {
                "ok": True,
                "read_only": True,
                "next": form.get("current"),
                "message": "Explain this printed line; the user writes it on the paper.",
            }
        if not form.get("remaining"):
            return {
                "ok": True,
                "done": True,
                "next": None,
                "message": "Every field is filled. Call review_form.",
            }
        return {
            "ok": True,
            "done": False,
            "next": form.get("current"),
            "remaining": form.get("remaining"),
        }

    def _tool_review_form(
        self, session: Session, args: dict[str, Any]
    ) -> dict[str, Any]:
        if session.form_id == "photo":
            return {
                "ok": True,
                "read_only": True,
                "message": "There is nothing to review in the app. Tell the user to check the paper form before submitting it at the counter.",
            }
        return self.engine.review_form(session)

    def _tool_read_form_photo(
        self, session: Session, args: dict[str, Any]
    ) -> dict[str, Any]:
        analysis = session.form_analysis
        if not analysis:
            return {"ok": False, "error": "no_photo"}
        state = self.engine.form_state(session)
        fields = [
            {
                "key": item.get("key", ""),
                "label": item.get("label", ""),
                "meaning": item.get("meaning", item.get("explain", "")),
                "expected": item.get("expected", ""),
                "filled": bool(item.get("filled")),
                "blank": not bool(item.get("filled")),
                "required": bool(item.get("required")),
            }
            for item in state.get("fields", [])
            if item.get("label")
        ]
        if not fields:
            fields = [
                {
                    "key": "",
                    "label": item.get("plain") or item.get("label", ""),
                    "meaning": item.get("plain") or item.get("label", ""),
                    "expected": item.get("expected", ""),
                    "filled": bool(item.get("filled")),
                    "blank": item.get("filled") is not True,
                    "required": bool(item.get("required")),
                }
                for item in analysis.get("fields") or []
                if item.get("label")
            ]
        return {
            "ok": True,
            "form_id": session.form_id or "",
            "read_only": session.form_id == "photo",
            "title": analysis.get("title", ""),
            "form_type": analysis.get("form_type", ""),
            "service": analysis.get("service", ""),
            "summary": analysis.get("summary", ""),
            "notes": analysis.get("notes", ""),
            "current": state.get("current"),
            "guide_index": state.get("guide_index", 0),
            "fields": fields,
            "filled": sum(1 for item in fields if item["filled"]),
            "blank": sum(1 for item in fields if item["blank"]),
            "total": len(fields),
            "note": (
                "Explain the current line from this photo. The user writes the "
                "answer on the paper; never store or ask for an answer here."
            ),
        }

    def _tool_set_language(
        self, session: Session, args: dict[str, Any]
    ) -> dict[str, Any]:
        lang = str(args.get("lang") or "").strip().lower()
        if lang not in LANGS:
            return {"ok": False, "error": "unsupported_language"}
        session.lang = lang
        return {
            "ok": True,
            "lang": lang,
            "language": self.content.language_name(lang),
        }

    def _tool_set_speech_rate(
        self, session: Session, args: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            rate = float(args.get("rate"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "invalid_rate"}
        session.speech_rate = round(max(0.6, min(1.2, rate)), 2)
        return {"ok": True, "rate": session.speech_rate}

    def _tool_load_demo(
        self, session: Session, args: dict[str, Any]
    ) -> dict[str, Any]:
        session.profile = demo_profile()
        session.demo = True
        matches = match_schemes(session.profile, self.content, limit=3)
        session.matches = [self._raw_match(match) for match in matches]
        session.transition("MATCH")
        return {
            "ok": True,
            "profile": self._profile_view(session),
            "matches": self._matches_payload(session, matches),
            "note": "Clearly say this is a demo profile, not the user's own details.",
        }

    def _tool_get_updates(
        self, session: Session, args: dict[str, Any]
    ) -> dict[str, Any]:
        data = self.updates.latest(session.lang, refresh=False)
        return {
            "ok": True,
            "last_verified": data.get("last_verified", ""),
            "source": data.get("source", ""),
            "entries": (data.get("entries") or [])[:3],
            "new_schemes": (data.get("new_schemes") or [])[:3],
        }

    # ------------------------------------------------------------- helpers
    def _matches_payload(
        self, session: Session, matches: list[Any]
    ) -> list[dict[str, Any]]:
        payload = []
        for match in matches:
            view = match.as_dict(self.content, session.lang)
            payload.append(
                {
                    "id": view["id"],
                    "name": view["name"],
                    "status": view["status"],
                    "benefit": view["benefit"],
                    "amount": view["amount"],
                    "documents": view["docs"],
                    "where": view["where"],
                    "reasons": view["reasons"],
                    "missing_documents": view["missing_docs"],
                }
            )
        return payload

    @staticmethod
    def _raw_match(match: Any) -> dict[str, Any]:
        return {
            "scheme_id": match.scheme_id,
            "status": match.status,
            "score": match.score,
            "reasons": match.reasons,
            "missing_docs": match.missing_docs,
        }

    def _profile_view(self, session: Session) -> dict[str, Any]:
        profile = session.profile
        view: dict[str, Any] = {}
        if profile.get("name"):
            view["name"] = profile["name"]
        for key in ("age", "income", "family_size", "children"):
            if profile.get(key) is not None:
                view[key] = profile[key]
        if profile.get("state"):
            state = self.content.state_by_code(str(profile["state"]))
            view["state"] = state["name"] if state else profile["state"]
        if profile.get("work_type"):
            view["work"] = self.content.work_name(
                str(profile["work_type"]), session.lang
            )
        if profile.get("gender"):
            view["gender"] = profile["gender"]
        if profile.get("area"):
            view["area"] = profile["area"]
        for key in ("has_aadhaar", "has_bank", "has_ration"):
            if profile.get(key) is not None:
                view[key] = bool(profile[key])
        return view

    def _missing_profile(self, session: Session) -> list[dict[str, str]]:
        missing = [
            key
            for key in (
                "age",
                "state",
                "work_type",
                "income",
                "family_size",
                "has_aadhaar",
                "has_bank",
                "has_ration",
            )
            if session.profile.get(key) is None
        ]
        return [
            {
                "field": key,
                "question": self.content.profile_question(key, session.lang),
            }
            for key in missing[:3]
        ]

    def _coerce_profile(self, key: str, value: Any) -> Any | None:
        if key == "name":
            text = str(value or "").strip()
            if not text or any(char.isdigit() for char in text):
                return None
            return text[:60]
        if key in {"age", "income", "family_size", "children"}:
            number = parse_number(str(value))
            if number is None:
                return None
            if key == "age" and not 1 <= number <= 120:
                return None
            if key != "age" and number < 0:
                return None
            return number
        if key == "state":
            return self._resolve_state(str(value or ""))
        if key == "work_type":
            return self._resolve_work(str(value or ""))
        if key == "gender":
            normalized = normalize_text(str(value))
            if normalized in {"female", "woman", "mahila", "महिला", "स्त्री", "মহিলা", "பெண்", "మహిళ"}:
                return "female"
            if normalized in {"male", "man", "purush", "पुरुष", "পুরুষ", "ஆண்", "పురుషుడు"}:
                return "male"
            if normalized in {"other", "transgender", "अन्य", "অন্য", "பிற", "ఇతర"}:
                return "other"
            return None
        if key == "area":
            normalized = normalize_text(str(value))
            if normalized in {"urban", "city", "sheher", "शहर", "শহর", "நகரம்", "నగరం"}:
                return "urban"
            if normalized in {"rural", "village", "gaon", "गाँव", "गांव", "গ্রাম", "கிராமம்", "గ్రామం"}:
                return "rural"
            return None
        if key in {"has_aadhaar", "has_bank", "has_ration"}:
            if isinstance(value, bool):
                return value
            parsed = parse_yes_no(str(value))
            if parsed is not None:
                return parsed
            normalized = normalize_text(str(value))
            if any(word in normalized for word in {"nahi", "nahin", "no", "नहीं", "नाही", "না", "இல்லை", "కాదు"}):
                return False
            if any(word in normalized for word in {"hai", "haan", "yes", "हाँ", "है", "आहे", "আছে", "உண்டு", "ఉంది"}):
                return True
            return None
        return None

    def _resolve_state(self, value: str) -> str | None:
        raw = value.strip()
        if not raw:
            return None
        code = raw.upper()
        if self.content.state_by_code(code):
            return code
        normalized = normalize_text(raw)
        for state in self.content.states:
            names = [normalize_text(state["name"])] + [
                normalize_text(alias) for alias in state.get("aliases", [])
            ]
            if normalized in names:
                return state["code"]
        for city, city_code in self.content.cities.items():
            if normalize_text(city) in normalized:
                return city_code
        best_code = None
        best_score = 0
        tokens = set(normalized.split())
        for state in self.content.states:
            names = [state["name"], *state.get("aliases", [])]
            for name in names:
                score = len(tokens & set(normalize_text(name).split()))
                if score > best_score:
                    best_code, best_score = state["code"], score
        return best_code if best_score else None

    def _resolve_work(self, value: str) -> str | None:
        raw = value.strip().lower()
        if raw in self.content.lexicon["work"]:
            return raw
        normalized = normalize_text(raw)
        synonyms = {
            "farmer": ["farmer", "farming", "kisan", "kheti", "खेती", "शेतकरी", "விவசாயம்", "కృషి"],
            "labourer": ["labour", "labor", "mazdoor", "majdur", "मज़दूरी", "मजुरी", "கூலி", "కూలి"],
            "domestic_help": ["domestic", "housemaid", "kaam", "घर का काम", "घरकाम", "বাড়ির কাজ"],
            "driver": ["driver", "driving", "ड्राइविंग", "ஓட்டுநர்", "డ్రైవింగ్"],
            "vendor": ["vendor", "hawker", "feri", "फेरी", "வியாபாரம்", "వ్యాపారం"],
            "construction": ["construction", "building", "निर्माण", "बांधकाम", "கட்டுமானம்"],
            "sanitation": ["sanitation", "cleaning", "safai", "सफाई", "சுத்தம்", "శుభ్రత"],
            "tailor": ["tailor", "darzi", "दर्ज़ी", "शिंपी", "தையல்", "దర్జీ"],
            "security": ["security", "guard", "सुरक्षा", "காவலர்", "సెక్యూరిటీ"],
            "artisan": ["artisan", "handicraft", "हाथ का काम", "கைவேலை", "చేతి పని"],
            "other_informal": ["daily wage", "dihari", "दिहाड़ी", "रोजंदारी", "দিনমজুরি"],
        }
        for code, words in synonyms.items():
            if any(word in normalized for word in words):
                return code
        for code in self.content.lexicon["work"]:
            for lang in LANGS:
                name = normalize_text(
                    self.content.loc(self.content.lexicon["work"][code], lang)
                )
                if name and (name in normalized or normalized in name):
                    return code
        return None

    def _history(self, session: Session) -> list[dict[str, Any]]:
        limit = max(0, self.settings.agent_max_history)
        history = session.chat_history[-limit:] if limit else []
        return [
            {"role": item["role"], "text": item["text"]}
            for item in history
            if item.get("role") in {"user", "assistant"} and item.get("text")
        ]

    def _append_chat(self, session: Session, user_text: str, say: str) -> None:
        session.chat_history.extend(
            [
                {"role": "user", "text": user_text},
                {"role": "assistant", "text": say},
            ]
        )
        limit = max(2, self.settings.agent_max_history * 2)
        if len(session.chat_history) > limit:
            session.chat_history = session.chat_history[-limit:]

    def _remember_language(self, session: Session, text: str) -> None:
        requested = detect_language_request(text)
        if requested:
            session.lang = requested
            return
        lang, confidence = detect_language(text, session.lang)
        if confidence >= 0.75 and lang in LANGS:
            session.lang = lang

    def _fallback_line(self, session: Session) -> str:
        return self.content.t(session.lang, "agent_retry")

    @staticmethod
    def _clean(text: str) -> str:
        text = re.sub(r"[*_#`]+", "", text or "")
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) > 300:
            cut = text.rfind(". ", 0, 300)
            text = text[: cut + 1] if cut > 120 else text[:300].rsplit(" ", 1)[0] + "."
        return text
