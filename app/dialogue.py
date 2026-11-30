"""Voice-first dialogue state machine.

States: GREET -> PROFILE -> MATCH -> EXPLAIN -> CHECKLIST -> SCAN -> FILL -> REVIEW

Every transition is deterministic.  Optional LLM/voice services can improve
the wording, but they never decide eligibility, amounts, documents or what
counts as the latest scheme.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from .content import DEFAULT_LANG, LANGS, Content
from .nlu import (
    detect_benefit_intent,
    detect_command,
    detect_language,
    detect_language_request,
    detect_question_topic,
    looks_like_question,
    match_work,
    normalize_text,
    parse_choice,
    parse_digits_field,
    parse_ifsc,
    parse_name,
    parse_profile_answer,
    parse_text,
    parse_yes_no,
)
from .numbers import amount_to_speech, mask_number, number_to_words, parse_number, speak_digits
from .rules import Match, demo_profile, match_schemes
from .scan import ScanVerdict
from .sessions import Session, SessionStore
from .updates import CatalogUpdates

STATES = ("GREET", "PROFILE", "MATCH", "EXPLAIN", "CHECKLIST", "SCAN", "FILL", "REVIEW")
COMMON_STATES = ["MH", "UP", "BR", "WB", "TN", "TG", "KA", "GJ", "RJ", "MP", "DL", "PB"]


@dataclass
class TurnResult:
    say: str
    speech: str
    state: str
    lang: str
    rate: float
    ui: dict[str, Any]
    deleted: bool = False
    ended: bool = False
    session_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        payload = {
            "say": self.say,
            "speech": self.speech,
            "state": self.state,
            "lang": self.lang,
            "rate": self.rate,
            "ui": self.ui,
            "deleted": self.deleted,
            "ended": self.ended,
        }
        if self.session_id:
            payload["session_id"] = self.session_id
        return payload


def _join(*parts: str) -> str:
    return " ".join(part.strip() for part in parts if part and part.strip())


class DialogueEngine:
    def __init__(self, content: Content, store: SessionStore, updates: CatalogUpdates) -> None:
        self.content = content
        self.store = store
        self.updates = updates

    # ------------------------------------------------------------------ setup
    def create(self, lang: str = "hi", *, demo: bool = False) -> TurnResult:
        session = self.store.create(lang if lang in LANGS else DEFAULT_LANG, demo=demo)
        if demo:
            result = self._load_demo(session)
        else:
            say = _join(self._t(session, "greeting"), self._t(session, "language_question"))
            result = self._result(
                session,
                say,
                prompt=self._t(session, "language_question"),
                options=self._greet_options(session),
                input_override=self._language_input(session),
            )
        result.session_id = session.id
        return result

    # --------------------------------------------------------------- dispatcher
    def handle(
        self,
        session: Session,
        text: str = "",
        *,
        input_type: str = "text",
        confidence: float | None = None,
        action: dict[str, Any] | None = None,
    ) -> TurnResult:
        session.turn_count += 1
        text = (text or "").strip()

        if action:
            if action.get("type") == "option":
                text = str(action.get("value", ""))
            else:
                result = self._handle_action(session, action)
                if result is not None:
                    return result

        if input_type == "silence":
            return self._silence(session)
        if input_type == "stuck":
            return self._stuck(session)

        if confidence is not None and text and confidence < 0.6:
            return self._low_confidence(session)

        if not text:
            return self._empty(session)

        language = detect_language_request(text)
        if language:
            return self._switch_language(
                session,
                language,
                auto=False,
                start_after=session.state == "GREET",
            )

        detected, confidence = detect_language(text, session.lang)
        if detected != session.lang and confidence >= 0.75:
            # Native scripts and clear English sentences can switch the reply
            # language.  In the middle of a form we only switch on a very
            # strong signal so a Hinglish answer is not lost.
            safe_states = {"GREET", "MATCH", "EXPLAIN", "CHECKLIST", "SCAN", "REVIEW"}
            strong = confidence >= 0.95 or session.state in safe_states
            if strong:
                return self._switch_language(
                    session,
                    detected,
                    auto=True,
                    start_after=session.state == "GREET",
                )

        intent = detect_command(text)
        # "पैसा"/"paise" is a free-warning shortcut, but it must not swallow a
        # real question such as "कितना पैसा मिलेगा?".
        if intent == "free" and looks_like_question(text) and detect_question_topic(text) != "free":
            intent = None
        if intent and self._command_allowed(session, intent):
            result = self._handle_command(session, intent, text)
            if result is not None:
                return result

        session.silence_count = 0
        if session.state == "GREET":
            return self._handle_greet(session, text)
        if session.state == "PROFILE":
            return self._handle_profile(session, text)
        if session.state == "MATCH":
            return self._handle_match(session, text)
        if session.state == "EXPLAIN":
            return self._handle_match(session, text)
        if session.state == "CHECKLIST":
            return self._handle_checklist(session, text)
        if session.state == "SCAN":
            return self._handle_scan_text(session, text)
        if session.state == "FILL":
            if session.form_id == "photo":
                return self._handle_photo_guide(session, text)
            return self._handle_fill(session, text)
        if session.state == "REVIEW":
            return self._handle_review(session, text)
        return self._result(session, self._t(session, "home_prompt"))

    def _handle_action(self, session: Session, action: dict[str, Any]) -> TurnResult | None:
        kind = str(action.get("type", ""))
        if kind == "language":
            return self._switch_language(
                session,
                str(action.get("lang", "hi")),
                auto=False,
                start_after=session.state == "GREET",
            )
        if kind == "demo":
            return self._load_demo(session)
        if kind == "scan":
            return self._start_scan(session)
        if kind == "guide":
            return self._start_fill(session, "guide")
        if kind == "select_scheme":
            scheme_id = str(action.get("scheme_id", ""))
            if scheme_id in self.content.schemes:
                return self._start_checklist(session, scheme_id)
            return self._result(session, self._t(session, "apply_which"))
        if kind == "refresh_catalog":
            return self._updates_reply(session, refresh=True)
        if kind == "delete":
            return self._delete(session)
        if kind == "start_over":
            session.reset_flow()
            say = _join(self._t(session, "greeting"), self._t(session, "language_question"))
            return self._result(
                session,
                say,
                prompt=self._t(session, "language_question"),
                options=self._greet_options(session),
                input_override=self._language_input(session),
            )
        if kind == "back":
            return self._back_reply(session)
        if kind == "repeat":
            return self._repeat_reply(session)
        if kind == "silence":
            return self._silence(session)
        if kind == "stuck":
            return self._stuck(session)
        return None

    # --------------------------------------------------------------- commands
    @staticmethod
    def _command_allowed(session: Session, intent: str) -> bool:
        always = {
            "repeat", "slower", "meaning", "back", "stop", "help", "privacy",
            "otp", "language", "updates", "start", "bye",
        }
        if session.form_id == "photo" and session.state == "FILL":
            # A photographed form is read aloud, not filled in the app.  Only
            # navigation and explanation commands make sense here.
            return intent in {
                "repeat", "slower", "meaning", "back", "stop", "help", "privacy",
                "otp", "language", "updates", "start", "bye", "more",
            }
        if intent in always:
            return True
        if session.state == "PROFILE":
            return False
        if intent in {"apply", "more"}:
            return session.state in {"MATCH", "EXPLAIN"}
        if intent in {"scan", "guide"}:
            return session.state in {"CHECKLIST", "SCAN"}
        if intent == "spell":
            return session.state == "FILL"
        if intent == "keypad":
            return session.state in {"PROFILE", "FILL"}
        if intent == "submit":
            return session.state == "REVIEW"
        if intent == "free":
            return session.state not in {"PROFILE", "FILL"}
        return False

    def _handle_command(self, session: Session, intent: str, text: str) -> TurnResult | None:
        photo_guide = session.form_id == "photo" and session.state == "FILL"
        if intent == "more" and photo_guide:
            return self._next_photo_item(session)
        if intent == "repeat":
            return self._repeat_reply(session)
        if intent == "slower":
            session.speech_rate = 0.72
            return self._result(
                session,
                session.last_say or self._current_prompt(session),
                prompt=self._current_prompt(session),
            )
        if intent == "meaning":
            return self._meaning_reply(session)
        if intent == "back":
            return self._back_reply(session)
        if intent == "stop":
            return self._result(
                session,
                self._t(session, "stop"),
                prompt=self._current_prompt(session),
            )
        if intent == "help":
            return self._result(
                session,
                _join(self._t(session, "help"), self._t(session, "more_help"), self._current_prompt(session)),
                prompt=self._current_prompt(session),
            )
        if intent == "privacy":
            return self._result(
                session,
                _join(self._t(session, "privacy_tip"), self._current_prompt(session)),
                prompt=self._current_prompt(session),
            )
        if intent == "otp":
            return self._result(
                session,
                _join(self._t(session, "no_otp"), self._current_prompt(session)),
                prompt=self._current_prompt(session),
            )
        if intent == "free":
            return self._result(
                session,
                _join(self._t(session, "free_warning"), self._current_prompt(session)),
                prompt=self._current_prompt(session),
            )
        if intent == "language":
            return self._result(
                session,
                self._t(session, "language_question"),
                prompt=self._t(session, "language_question"),
                options=self._language_options(session),
                input_override=self._language_input(session),
            )
        if intent == "updates":
            # A user asking for "new schemes" is an explicit refresh request.
            return self._updates_reply(session, refresh=True)
        if intent == "start":
            session.reset_flow()
            say = _join(self._t(session, "greeting"), self._t(session, "language_question"))
            return self._result(
                session,
                say,
                prompt=self._t(session, "language_question"),
                options=self._greet_options(session),
                input_override=self._language_input(session),
            )
        if intent == "bye":
            return self._bye(session)
        if intent == "apply":
            return self._handle_apply(session, text)
        if intent == "more":
            return self._next_explanation(session)
        if intent == "scan":
            return self._start_scan(session)
        if intent == "guide":
            return self._start_fill(session, "guide")
        if intent == "spell":
            return self._spell_mode(session)
        if intent == "keypad":
            return self._keypad_hint(session)
        if intent == "submit":
            return self._submit_reply(session)
        return None

    def _repeat(self, session: Session) -> TurnResult:
        say = session.last_say or self._current_prompt(session)
        return self._result(session, say, prompt=session.last_prompt or self._current_prompt(session))

    def _repeat_reply(self, session: Session) -> TurnResult:
        """Repeat the pending line without re-reading safety scaffolding.

        Wake words and UI buttons send an empty-text ``repeat`` action.  In a
        photographed form the last spoken answer contains the one-time
        explanation that the app will not fill it in; repeating that whole
        answer is noisy, so only the current printed line is repeated.
        """
        if session.form_id == "photo" and session.state == "FILL":
            return self._repeat_photo_item(session)
        return self._repeat(session)

    def _meaning_reply(self, session: Session) -> TurnResult:
        if session.state == "PROFILE":
            field = self._profile_field(session)
            hint = self.content.profile_hint(field, session.lang)
            question = self.content.profile_question(field, session.lang)
            return self._result(
                session,
                _join(self._t(session, "field_explain", explain=hint), question),
                prompt=question,
            )
        if session.form_id == "photo" and session.state == "FILL":
            return self._repeat_photo_item(session, detailed=True)
        if session.state == "FILL":
            field = self._current_field(session)
            if field:
                explain = self.content.loc(field["explain"], session.lang)
                question = self.content.loc(field["question"], session.lang)
                return self._result(
                    session,
                    _join(self._t(session, "field_explain", explain=explain), question),
                    prompt=question,
                )
        if session.state in {"MATCH", "EXPLAIN"}:
            if session.matches:
                say, speech = self._scheme_explanation_text(session, session.explain_index)
                return self._result(
                    session,
                    _join(say, self._t(session, "more_or_apply")),
                    speech=_join(speech, self._t(session, "more_or_apply")),
                    prompt=self._t(session, "more_or_apply"),
                )
        if session.state == "CHECKLIST" and session.selected_scheme:
            return self._result(
                session,
                _join(self._checklist_text(session), self._t(session, "scan_cta")),
                prompt=self._t(session, "scan_cta"),
            )
        if session.state == "REVIEW":
            return self._submit_reply(session)
        return self._result(
            session,
            _join(self._t(session, "help"), self._current_prompt(session)),
            prompt=self._current_prompt(session),
        )

    def _back_reply(self, session: Session) -> TurnResult:
        if session.state == "PROFILE":
            session.profile_index = max(0, session.profile_index - 1)
            session.profile_failures = 0
            question = self._profile_prompt(session)
            return self._result(
                session,
                _join(self._t(session, "back_done"), question),
                prompt=self.content.profile_question(self._profile_field(session), session.lang),
            )
        if session.state in {"MATCH", "EXPLAIN"}:
            if session.matches:
                session.explain_index = max(0, session.explain_index - 1)
                session.transition("EXPLAIN")
                say, speech = self._scheme_explanation_text(session, session.explain_index)
                return self._result(
                    session,
                    _join(self._t(session, "back_done"), say, self._t(session, "more_or_apply")),
                    speech=_join(self._t(session, "back_done"), speech, self._t(session, "more_or_apply")),
                    prompt=self._t(session, "more_or_apply"),
                )
        if session.state == "CHECKLIST" and session.selected_scheme:
            session.transition("EXPLAIN")
            say, speech = self._scheme_explanation_text(session, session.explain_index)
            return self._result(
                session,
                _join(self._t(session, "back_done"), say, self._t(session, "more_or_apply")),
                speech=_join(self._t(session, "back_done"), speech, self._t(session, "more_or_apply")),
                prompt=self._t(session, "more_or_apply"),
            )
        if session.state == "SCAN" and session.selected_scheme:
            session.transition("CHECKLIST")
            return self._result(
                session,
                _join(self._t(session, "back_done"), self._checklist_text(session), self._t(session, "scan_cta")),
                prompt=self._t(session, "scan_cta"),
            )
        if session.form_id == "photo" and session.state == "FILL":
            if session.form_fields:
                session.field_index = max(0, session.field_index - 1)
                return self._result(
                    session,
                    _join(
                        self._t(session, "photo_guide_back"),
                        self._photo_item_text(session),
                        self._t(session, "photo_guide_next_prompt"),
                    ),
                    prompt=self._t(session, "photo_guide_next_prompt"),
                    options=self._photo_guide_options(session),
                    input_override=self._photo_guide_input(session),
                )
        if session.state == "FILL":
            previous = self._previous_answered_index(session)
            if previous is not None:
                session.field_index = previous
                field = self._current_field(session)
                if field:
                    session.answers.pop(field["key"] if "key" in field else "", None)
                question = self._field_question(session)
                return self._result(
                    session,
                    _join(self._t(session, "back_done"), question),
                    prompt=question,
                )
        if session.state == "REVIEW":
            session.transition("FILL")
            session.field_index = self._last_answered_index(session)
            field = self._current_field(session)
            if field:
                session.answers.pop(field["key"], None)
                question = self._field_question(session)
                return self._result(
                    session,
                    _join(self._t(session, "back_done"), question),
                    prompt=question,
                )
        if session.state == "GREET":
            return self._result(
                session,
                _join(self._t(session, "back_done"), self._t(session, "home_prompt")),
                prompt=self._t(session, "language_question"),
            )
        return self._result(
            session,
            _join(self._t(session, "back_done"), self._current_prompt(session)),
            prompt=self._current_prompt(session),
        )

    def _spell_mode(self, session: Session) -> TurnResult:
        if session.state == "FILL":
            field = self._current_field(session)
            if field and field.get("spellable"):
                session.spell_mode = True
                question = self._field_question(session)
                return self._result(
                    session,
                    _join(self._t(session, "spell_mode"), question),
                    prompt=question,
                )
        return self._result(
            session,
            _join(self._t(session, "help"), self._current_prompt(session)),
            prompt=self._current_prompt(session),
        )

    def _keypad_hint(self, session: Session) -> TurnResult:
        if session.state in {"PROFILE", "FILL"}:
            return self._result(
                session,
                _join(self._t(session, "number_keypad"), self._current_prompt(session)),
                prompt=self._current_prompt(session),
                input_override={"mode": "number", "keypad": True, "options": []},
            )
        return self._result(
            session,
            _join(self._t(session, "help"), self._current_prompt(session)),
            prompt=self._current_prompt(session),
        )

    def _submit_reply(self, session: Session) -> TurnResult:
        if session.state == "REVIEW":
            return self._result(
                session,
                _join(self._t(session, "review_submit"), self._t(session, "ask_more")),
                prompt=self._t(session, "ask_more"),
            )
        return self._start_scan(session)

    # ------------------------------------------------------------------ greet
    def _handle_greet(self, session: Session, text: str) -> TurnResult:
        normalized = normalize_text(text)
        if "demo" in normalized or "सुनीता" in text or "sunita" in normalized:
            return self._load_demo(session)
        if detect_benefit_intent(text) or parse_yes_no(text) is True:
            return self._start_profile(session)
        return self._result(
            session,
            _join(self._t(session, "home_prompt"), self._t(session, "benefit_example")),
            prompt=self._t(session, "home_prompt"),
            options=self._greet_options(session),
            input_override=self._language_input(session),
        )

    def _start_profile(self, session: Session) -> TurnResult:
        session.transition("PROFILE")
        session.profile_index = 0
        session.profile_failures = 0
        session.profile = {}
        question = self.content.profile_question(self._profile_field(session), session.lang)
        say = _join(
            self._t(session, "start_profile"),
            self._t(session, "profile_progress", n=1, total=8),
            question,
        )
        return self._result(session, say, prompt=question)

    # ---------------------------------------------------------------- profile
    def _profile_field(self, session: Session) -> str:
        order = self.content.profile["order"]
        index = min(max(session.profile_index, 0), len(order) - 1)
        return order[index]

    def _profile_prompt(self, session: Session) -> str:
        field = self._profile_field(session)
        return _join(
            self._t(session, "profile_progress", n=session.profile_index + 1, total=8),
            self.content.profile_question(field, session.lang),
        )

    def _handle_profile(self, session: Session, text: str) -> TurnResult:
        field = self._profile_field(session)
        result = parse_profile_answer(field, text, session.lang, self.content)
        question = self.content.profile_question(field, session.lang)

        if result.error:
            session.profile_failures += 1
            message = self._t(session, result.error, **result.params) if result.params else self._t(session, result.error)
            if session.profile_failures >= 2:
                say = _join(self._t(session, "two_failures"), message, self.content.profile_hint(field, session.lang), question)
                session.profile_failures = 2
            else:
                say = _join(message, question)
            return self._result(session, say, prompt=question)

        session.profile[field] = result.value
        for key, value in result.extras.items():
            if key in {"children", "gender", "area"}:
                session.profile[key] = value
        session.profile_index += 1
        session.profile_failures = 0

        if session.profile_index >= len(self.content.profile["order"]):
            return self._finish_profile(session)

        next_field = self._profile_field(session)
        next_question = self.content.profile_question(next_field, session.lang)
        say = _join(
            self._t(session, "answer_saved"),
            self._t(session, "profile_progress", n=session.profile_index + 1, total=8),
            next_question,
        )
        return self._result(session, say, prompt=next_question)

    def _finish_profile(self, session: Session) -> TurnResult:
        matches = match_schemes(session.profile, self.content, limit=3)
        session.matches = [self._raw_match(match) for match in matches]
        session.transition("MATCH")
        if not matches:
            return self._result(
                session,
                _join(self._t(session, "profile_done"), self._t(session, "no_match"), self._t(session, "ask_more")),
                prompt=self._t(session, "ask_more"),
                options=self._review_options(session),
            )
        session.explain_index = 0
        session.selected_scheme = matches[0].scheme_id
        say, speech = self._scheme_explanation_text(session, 0)
        full = _join(
            self._t(session, "profile_done"),
            self._t(session, "match_intro"),
            self._t(session, "scheme_count", n=len(matches)),
            self._t(session, "first_scheme"),
            say,
            self._t(session, "more_or_apply"),
        )
        full_speech = _join(
            self._t(session, "profile_done"),
            self._t(session, "match_intro"),
            self._t(session, "scheme_count", n=len(matches)),
            self._t(session, "first_scheme"),
            speech,
            self._t(session, "more_or_apply"),
        )
        return self._result(
            session,
            full,
            speech=full_speech,
            prompt=self._t(session, "more_or_apply"),
            options=self._scheme_options(session),
        )

    def _load_demo(self, session: Session) -> TurnResult:
        session.demo = True
        session.profile = demo_profile()
        session.profile_index = len(self.content.profile["order"])
        matches = match_schemes(session.profile, self.content, limit=3)
        session.matches = [self._raw_match(match) for match in matches]
        session.transition("MATCH")
        session.explain_index = 0
        if not matches:
            return self._result(
                session,
                _join(self._t(session, "demo_profile_loaded"), self._t(session, "no_match")),
                prompt=self._t(session, "ask_more"),
                options=self._review_options(session),
            )
        session.selected_scheme = matches[0].scheme_id
        say, speech = self._scheme_explanation_text(session, 0)
        prefix = _join(self._t(session, "demo_profile_loaded"), self._profile_summary(session))
        full = _join(
            prefix,
            self._t(session, "match_intro"),
            self._t(session, "scheme_count", n=len(matches)),
            self._t(session, "first_scheme"),
            say,
            self._t(session, "more_or_apply"),
        )
        full_speech = _join(
            prefix,
            self._t(session, "match_intro"),
            self._t(session, "scheme_count", n=len(matches)),
            self._t(session, "first_scheme"),
            speech,
            self._t(session, "more_or_apply"),
        )
        return self._result(
            session,
            full,
            speech=full_speech,
            prompt=self._t(session, "more_or_apply"),
            options=self._scheme_options(session),
        )

    # ------------------------------------------------------------------ match
    def _handle_match(self, session: Session, text: str) -> TurnResult:
        if session.matches and (looks_like_question(text) or detect_benefit_intent(text)):
            return self._answer_scheme_question(session, text)
        if not session.matches:
            return self._result(
                session,
                _join(self._t(session, "no_match"), self._t(session, "ask_more")),
                prompt=self._t(session, "ask_more"),
                options=self._review_options(session),
            )
        return self._result(
            session,
            _join(self._t(session, "more_or_apply"), self._t(session, "more_help")),
            prompt=self._t(session, "more_or_apply"),
            options=self._scheme_options(session),
        )

    def _answer_scheme_question(self, session: Session, text: str) -> TurnResult:
        view = self._match_view(session, session.explain_index)
        topic = detect_question_topic(text)
        if topic == "amount":
            say = view["benefit"]
            speech = say
        elif topic == "documents":
            say = _join(self._t(session, "documents_heading"), ": ", ", ".join(view["docs"]))
            speech = say
        elif topic == "where":
            say = _join(self._t(session, "where_heading"), ": ", view["where"])
            speech = say
        elif topic == "free":
            say = self._t(session, "free_warning")
            speech = say
        elif topic == "how":
            say = _join(self._t(session, "apply"), ":", self._t(session, "scan_cta"), self._t(session, "guide_cta"))
            speech = say
        elif topic in {"time", "status"}:
            say = self._t(session, "official_note")
            speech = say
        elif detect_benefit_intent(text):
            say, speech = self._scheme_explanation_text(session, session.explain_index)
        else:
            say = self._t(session, "off_topic")
            speech = say
        prompt = self._t(session, "more_or_apply")
        return self._result(
            session,
            _join(say, prompt),
            speech=_join(speech, prompt),
            prompt=prompt,
            options=self._scheme_options(session),
        )

    def _next_explanation(self, session: Session) -> TurnResult:
        if not session.matches:
            return self._result(
                session,
                _join(self._t(session, "no_match"), self._t(session, "ask_more")),
                prompt=self._t(session, "ask_more"),
            )
        if session.explain_index + 1 >= len(session.matches):
            session.transition("EXPLAIN")
            return self._result(
                session,
                _join(self._t(session, "no_more_schemes"), self._t(session, "apply_which")),
                prompt=self._t(session, "apply_which"),
                options=self._scheme_options(session, include_apply=False),
            )
        session.explain_index += 1
        session.transition("EXPLAIN")
        session.selected_scheme = session.matches[session.explain_index]["scheme_id"]
        say, speech = self._scheme_explanation_text(session, session.explain_index)
        return self._result(
            session,
            _join(say, self._t(session, "more_or_apply")),
            speech=_join(speech, self._t(session, "more_or_apply")),
            prompt=self._t(session, "more_or_apply"),
            options=self._scheme_options(session),
        )

    def _handle_apply(self, session: Session, text: str) -> TurnResult:
        if session.state in {"CHECKLIST", "SCAN"}:
            return self._start_scan(session)
        if session.state == "FILL":
            question = self._field_question(session)
            return self._result(session, question, prompt=question)
        if session.state == "REVIEW":
            return self._submit_reply(session)
        scheme_id = self._find_scheme(session, text)
        if scheme_id:
            return self._start_checklist(session, scheme_id)
        if session.selected_scheme:
            return self._start_checklist(session, session.selected_scheme)
        if session.matches:
            return self._result(
                session,
                self._t(session, "apply_which"),
                prompt=self._t(session, "apply_which"),
                options=self._scheme_options(session, include_apply=False),
            )
        return self._result(
            session,
            _join(self._t(session, "no_match"), self._t(session, "ask_more")),
            prompt=self._t(session, "ask_more"),
        )

    def _find_scheme(self, session: Session, text: str) -> str | None:
        raw = text.strip()
        if raw.startswith("apply:") and raw[6:] in self.content.schemes:
            return raw[6:]
        normalized = normalize_text(raw)
        for match in session.matches:
            scheme_id = match["scheme_id"]
            if scheme_id in normalized:
                return scheme_id
            scheme = self.content.scheme(scheme_id)
            for lang in LANGS:
                name = normalize_text(self.content.loc(scheme["name"], lang))
                if name and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", normalized):
                    return scheme_id
        return None

    # -------------------------------------------------------------- checklist
    def build_checklist(self, session: Session, scheme_id: str) -> dict[str, Any] | None:
        """Select a scheme and prepare its document checklist (no wording)."""
        if scheme_id not in self.content.schemes:
            return None
        scheme = self.content.scheme(scheme_id)
        session.selected_scheme = scheme_id
        session.transition("CHECKLIST")
        session.checklist = {
            "scheme_id": scheme_id,
            "name": self.content.loc(scheme["name"], session.lang),
            "benefit": self.content.loc(scheme["benefit"], session.lang),
            "amount": scheme["amount"],
            "icon": scheme["icon"],
            "docs": [self.content.doc_name(doc, session.lang) for doc in scheme["docs"]][:4],
            "where": self.content.where_name(scheme["where_key"], session.lang),
            "free": True,
            "official_url": scheme.get("official_url", ""),
            "last_verified": self.content.catalog["last_verified"],
        }
        session.scan_attempts = 0
        session.scan_checked = False
        session.scan_used_ocr = False
        session.scan_source = None
        session.form_analysis = None
        return session.checklist

    def _start_checklist(self, session: Session, scheme_id: str) -> TurnResult:
        if self.build_checklist(session, scheme_id) is None:
            return self._result(session, self._t(session, "apply_which"))
        say = _join(
            self._checklist_text(session),
            self._t(session, "scan_cta"),
            self._t(session, "guide_cta"),
        )
        return self._result(
            session,
            say,
            prompt=self._t(session, "scan_cta"),
            options=self._checklist_options(session),
            input_override={"mode": "actions", "options": []},
        )

    def _checklist_text(self, session: Session) -> str:
        checklist = session.checklist or {}
        docs = ", ".join(checklist.get("docs", []))
        return _join(
            self._t(session, "checklist_intro", name=checklist.get("name", "")),
            f"{self._t(session, 'documents_heading')}: {docs}.",
            f"{self._t(session, 'where_heading')}: {checklist.get('where', '')}.",
            self._t(session, "free_warning"),
            self._t(session, "official_note"),
        )

    def _handle_checklist(self, session: Session, text: str) -> TurnResult:
        normalized = normalize_text(text)
        if "guide" in normalized or "गाइड" in text or "गाईड" in text or "கையேடு" in text or "గైడ్" in text:
            return self._start_fill(session, "guide")
        if "scan" in normalized or "photo" in normalized or "कैमरा" in text or "फोटो" in text:
            return self._start_scan(session)
        return self._result(
            session,
            _join(self._checklist_text(session), self._t(session, "scan_cta")),
            prompt=self._t(session, "scan_cta"),
            options=self._checklist_options(session),
        )

    def _start_scan(self, session: Session) -> TurnResult:
        if not session.selected_scheme:
            return self._result(
                session,
                self._t(session, "apply_which"),
                prompt=self._t(session, "apply_which"),
                options=self._scheme_options(session, include_apply=False),
            )
        session.form_analysis = None
        session.transition("SCAN")
        return self._result(
            session,
            _join(self._t(session, "scan_prompt"), self._t(session, "camera_tip")),
            prompt=self._t(session, "scan_prompt"),
            options=self._scan_options(session),
            input_override={"mode": "scan", "options": []},
        )

    def _handle_scan_text(self, session: Session, text: str) -> TurnResult:
        normalized = normalize_text(text)
        if "demo" in normalized:
            return self._start_fill(session, "demo")
        if "guide" in normalized:
            return self._start_fill(session, "guide")
        return self._result(
            session,
            _join(self._t(session, "scan_prompt"), self._t(session, "camera_tip")),
            prompt=self._t(session, "scan_prompt"),
            options=self._scan_options(session),
            input_override={"mode": "scan", "options": []},
        )

    def scan_result(self, session: Session, verdict: ScanVerdict) -> TurnResult:
        """Apply an in-memory photo-quality/OCR verdict to the dialogue."""
        if not session.selected_scheme:
            return self._result(session, self._t(session, "apply_which"))
        session.transition("SCAN")
        session.scan_attempts += 1
        session.scan_source = "scan"

        if not verdict.ok:
            if session.scan_attempts >= 2:
                return self._start_fill(
                    session,
                    "guide",
                    prefix=_join(
                        self._t(session, "scan_guide_fallback"),
                        self._t(session, "scan_guide_source"),
                    ),
                )
            message_key = verdict.message_key or "scan_retry"
            return self._result(
                session,
                self._t(session, message_key),
                prompt=self._t(session, "scan_prompt"),
                options=self._scan_options(session),
                input_override={"mode": "scan", "options": []},
            )

        if verdict.form and verdict.form.get("fields"):
            return self.photo_scan_result(session, verdict.form)

        session.form_analysis = None
        if not verdict.ocr_used:
            return self._start_fill(
                session,
                "scan",
                ocr_used=False,
                prefix=_join(
                    self._t(session, "scan_ocr_fallback"),
                    self._t(session, "scan_guide_source"),
                ),
            )
        return self._start_fill(session, "scan", ocr_used=True)

    # ------------------------------------------------------------------- fill
    def _start_fill(
        self,
        session: Session,
        source: str,
        *,
        ocr_used: bool | None = None,
        prefix: str | None = None,
        overview: bool = True,
    ) -> TurnResult:
        if not session.selected_scheme:
            return self._result(session, self._t(session, "apply_which"))
        scheme = self.content.scheme(session.selected_scheme)
        form = self.content.form(scheme["form_id"])
        fields = list(form["fields"])
        session.form_id = scheme["form_id"]
        session.form_fields = fields
        session.answers = {}
        for form_field, profile_field in (
            ("age", "age"),
            ("gender", "gender"),
            ("income", "income"),
            ("family_size", "family_size"),
        ):
            if form_field in fields and session.profile.get(profile_field) is not None:
                session.answers[form_field] = str(session.profile[profile_field])
        session.field_index = 0
        session.field_failures = 0
        session.spell_mode = False
        session.scan_checked = True
        session.scan_source = source
        session.scan_used_ocr = bool(ocr_used) if ocr_used is not None else source == "scan"
        session.transition("FILL")

        leading = prefix if prefix is not None else self._scan_prefix(session, len(fields))
        first = self._first_unanswered(session)
        if first >= len(fields):
            return self._review_result(session, prefix=leading)
        session.field_index = first
        question = self._field_question(session)
        parts = [leading]
        if overview:
            parts.append(self._t(session, "form_overview", n=len(fields)))
        parts.append(question)
        return self._result(session, _join(*parts), prompt=question)

    def _scan_prefix(self, session: Session, count: int) -> str:
        if session.scan_source == "guide":
            return _join(self._t(session, "scan_guide_fallback"), self._t(session, "scan_guide_source"))
        if session.scan_source == "demo":
            return _join(self._t(session, "scan_guide_fallback"), self._t(session, "ocr_demo_note"))
        if session.scan_source == "scan":
            return _join(self._t(session, "scan_ok", n=count), self._t(session, "scan_guide_source"))
        return ""

    def _ocr_prefix(self, session: Session, form: dict[str, Any]) -> str:
        """Describe a photographed form without reading any written values."""
        fields = [item for item in (form.get("fields") or []) if item.get("label")]
        labels = [str(item.get("plain") or item.get("label")) for item in fields[:4]]
        parts = [self._t(session, "form_read_ok", n=len(fields))]
        summary = str(form.get("summary") or "").strip()
        if summary and len(summary) <= 220:
            parts.append(summary)
        if labels:
            parts.append(f"{self._t(session, 'form_read_fields')}: {', '.join(labels)}.")
        filled = sum(1 for item in fields if item.get("filled"))
        if filled:
            parts.append(self._t(session, "form_read_filled", n=filled))
        parts.append(self._t(session, "form_read_start"))
        return _join(*parts)

    def _handle_fill(self, session: Session, text: str) -> TurnResult:
        field = self._current_field(session)
        if field is None:
            return self._review_result(session)
        field_key = field.get("key", "")
        if session.spell_mode:
            value = parse_name(text)
            if value is None:
                question = self._field_question(session)
                return self._result(
                    session,
                    _join(self._t(session, "spell_mode"), self._t(session, "field_invalid_name"), question),
                    prompt=question,
                )
            return self._save_field(session, field, value, value, value, sensitive=False)

        value, display, speech, error_key, error_params = self._parse_field_value(session, field, text)
        if value is None:
            session.field_failures += 1
            message = self._t(session, error_key or "field_invalid_generic", **error_params)
            question = self._field_question(session)
            if session.field_failures >= 2:
                example = self._field_example(field)
                say = _join(self._t(session, "two_failures"), message, self._t(session, "not_understood", example=example), question)
                session.field_failures = 2
            else:
                say = _join(message, question)
            return self._result(
                session,
                say,
                prompt=question,
                options=self._field_options(session, field),
                input_override=self._field_input(session, field),
            )
        return self._save_field(session, field, value, display, speech, sensitive=bool(field.get("sensitive")))

    def _parse_field_value(
        self,
        session: Session,
        field: dict[str, Any],
        text: str,
    ) -> tuple[str | None, str, str, str | None, dict[str, Any]]:
        field_key = field.get("key", "")
        field_type = field.get("type", "text")
        lang = session.lang

        if field_type == "name":
            value = parse_name(text)
            if value is None:
                return None, "", "", "field_invalid_name", {"example": self._field_example(field)}
            return value, value, value, None, {}

        if field_type in {"number", "decimal"}:
            value = parse_number(text, allow_float=field_type == "decimal")
            if value is None:
                return None, "", "", "field_invalid_number", {"example": self._field_example(field)}
            if "min" in field and value < field["min"] or "max" in field and value > field["max"]:
                if field_key == "age":
                    return None, "", "", "field_invalid_age", {}
                return None, "", "", "field_invalid_number", {"example": self._field_example(field)}
            display = str(int(value)) if field_type == "number" else str(value)
            spoken = display if field_type == "decimal" else number_to_words(int(value), lang)
            return display, display, spoken, None, {}

        if field_type == "digits":
            length = field.get("length")
            value = parse_digits_field(
                text,
                length=length,
                min_length=field.get("length_min", length or 4),
                max_length=field.get("length_max", length or 18),
                phone=field.get("mask") == "phone",
            )
            if value is None:
                if field_key == "aadhaar":
                    return None, "", "", "field_invalid_aadhaar", {}
                if field_key == "mobile":
                    return None, "", "", "field_invalid_phone", {}
                if field_key == "bank_account":
                    return None, "", "", "field_invalid_account", {}
                return None, "", "", "field_invalid_number", {"example": self._field_example(field)}
            masked = mask_number(value, field.get("mask", "account"))
            return value, masked, speak_digits(value), None, {}

        if field_type == "ifsc":
            value = parse_ifsc(text)
            if value is None:
                return None, "", "", "field_invalid_ifsc", {}
            return value, value, value, None, {}

        if field_type == "choice":
            value = parse_choice(text, field.get("options", {}), lang, self.content)
            if value is None:
                return None, "", "", "field_invalid_choice", {}
            display = self.content.loc(field["options"][value], lang)
            return value, display, display, None, {}

        if field_type == "yesno":
            value = parse_yes_no(text)
            if value is None:
                return None, "", "", "field_invalid_yesno", {}
            code = "yes" if value else "no"
            display = self._t(session, code)
            return code, display, display, None, {}

        # Text fields, with a few field-specific parsers.
        if field_key == "ration":
            compact = re.sub(r"[^A-Z0-9]", "", normalize_text(text).upper())
            if not (4 <= len(compact) <= 20):
                return None, "", "", "field_invalid_generic", {"example": self._field_example(field)}
            if compact.isdigit():
                return compact, mask_number(compact, "account"), speak_digits(compact), None, {}
            masked = compact[:2] + "X" * max(0, len(compact) - 6) + compact[-4:]
            return compact, masked, " ".join(compact), None, {}
        if field_key == "occupation":
            work = match_work(text, self.content)
            if work:
                display = self.content.work_name(work, lang)
                return display, display, display, None, {}
        value = parse_text(text, min_len=2, max_len=int(field.get("max_len", 120)))
        if value is None:
            return None, "", "", "field_invalid_generic", {"example": self._field_example(field)}
        return value, value, value, None, {}

    def _save_field(
        self,
        session: Session,
        field: dict[str, Any],
        value: str,
        display: str,
        speech_value: str,
        *,
        sensitive: bool,
    ) -> TurnResult:
        field_key = field.get("key", "")
        session.answers[field_key] = value
        session.field_failures = 0
        session.spell_mode = False
        saved = self._t(session, "field_saved", value=display)
        saved_speech = self._t(session, "field_saved", value=speech_value)
        if sensitive:
            saved = _join(saved, self._t(session, "masked_note"))
            saved_speech = _join(saved_speech, self._t(session, "masked_note"))
        next_index = self._first_unanswered(session)
        if next_index >= len(session.form_fields):
            return self._review_result(session, prefix=saved, speech_prefix=saved_speech)
        session.field_index = next_index
        question = self._field_question(session)
        remaining = sum(1 for key in session.form_fields if key not in session.answers)
        say = _join(saved, self._t(session, "questions_remaining", n=remaining), question)
        speech = _join(saved_speech, self._t(session, "questions_remaining", n=remaining), question)
        return self._result(session, say, speech=speech, prompt=question)

    def _review_result(
        self,
        session: Session,
        *,
        prefix: str = "",
        speech_prefix: str | None = None,
    ) -> TurnResult:
        session.transition("REVIEW")
        say = _join(
            prefix,
            self._t(session, "review_intro"),
            self._t(session, "review_next"),
            self._t(session, "review_submit"),
            self._t(session, "ask_more"),
        )
        speech = _join(
            speech_prefix if speech_prefix is not None else prefix,
            self._t(session, "review_intro"),
            self._t(session, "review_next"),
            self._t(session, "review_submit"),
            self._t(session, "ask_more"),
        )
        return self._result(
            session,
            say,
            speech=speech,
            prompt=self._t(session, "ask_more"),
            options=self._review_options(session),
        )

    def _handle_review(self, session: Session, text: str) -> TurnResult:
        if looks_like_question(text) or detect_benefit_intent(text):
            return self._answer_scheme_question(session, text)
        return self._review_result(session)

    # --------------------------------------------------------------- updates
    def _updates_reply(self, session: Session, *, refresh: bool) -> TurnResult:
        data = self.updates.latest(session.lang, refresh=refresh)
        verified = data.get("last_verified", "")
        parts = [self._t(session, "updates_intro", date=verified)]
        refresh_info = data.get("refresh", {})
        if refresh:
            reason = refresh_info.get("reason")
            if reason == "updated":
                parts.append(self._t(session, "updates_refresh_ok", date=verified))
            elif reason == "not_configured":
                parts.append(self._t(session, "updates_refresh_unavailable", date=verified))
            elif reason == "failed":
                parts.append(self._t(session, "updates_refresh_failed"))
        entries = data.get("entries") or []
        if entries:
            parts.append(self._t(session, "latest_schemes"))
            for entry in entries[:2]:
                parts.append(self._t(session, "update_item", title=entry["name"], detail=entry["detail"]))
        else:
            parts.append(self._t(session, "updates_none", date=verified))
        for scheme in data.get("new_schemes", [])[:2]:
            parts.append(self._t(session, "updates_new_scheme", name=scheme["name"]))
        parts.append(self._t(session, "updates_source", source=data.get("source", "")))
        if data.get("source_url"):
            parts.append(self._t(session, "updates_check_online", url=data["source_url"]))
        if int(data.get("stale_days", 0)) > 60:
            parts.append(self._t(session, "catalog_stale", days=data["stale_days"]))
        prompt = self._current_prompt(session)
        parts.append(prompt)
        return self._result(session, _join(*parts), prompt=prompt)

    # --------------------------------------------------------------- errors
    def _silence(self, session: Session) -> TurnResult:
        session.silence_count += 1
        prompt = self._current_prompt(session)
        if session.silence_count >= 3:
            session.silence_count = 0
            return self._result(
                session,
                _join(self._t(session, "two_failures"), prompt),
                prompt=prompt,
                options=self._fallback_options(session),
            )
        return self._result(session, _join(self._t(session, "silence"), prompt), prompt=prompt)

    def _stuck(self, session: Session) -> TurnResult:
        prompt = self._current_prompt(session)
        session.speech_rate = 0.72
        return self._result(
            session,
            self._t(session, "stuck", question=prompt),
            prompt=prompt,
            options=self._fallback_options(session),
        )

    def _low_confidence(self, session: Session) -> TurnResult:
        session.failure_count += 1
        prompt = self._current_prompt(session)
        if session.failure_count >= 2:
            session.failure_count = 0
            return self._result(
                session,
                _join(self._t(session, "two_failures"), prompt),
                prompt=prompt,
                options=self._fallback_options(session),
            )
        return self._result(session, _join(self._t(session, "no_confidence"), prompt), prompt=prompt)

    def _empty(self, session: Session) -> TurnResult:
        if session.state == "GREET":
            return self._result(
                session,
                _join(self._t(session, "home_prompt"), self._t(session, "benefit_example")),
                prompt=self._t(session, "home_prompt"),
                options=self._greet_options(session),
                input_override=self._language_input(session),
            )
        return self._result(
            session,
            _join(self._t(session, "help"), self._current_prompt(session)),
            prompt=self._current_prompt(session),
        )

    # ------------------------------------------------------------- language
    def _switch_language(
        self,
        session: Session,
        lang: str,
        *,
        auto: bool,
        start_after: bool = False,
    ) -> TurnResult:
        if lang not in LANGS:
            lang = DEFAULT_LANG
        session.lang = lang
        name = self.content.language_name(lang)
        key = "language_auto" if auto else "language_changed"
        prefix = (self.content.strings[session.lang].get(key) or self.content.strings[DEFAULT_LANG][key]).format(lang=name)
        if start_after:
            session.transition("PROFILE")
            session.profile_index = 0
            session.profile_failures = 0
            session.profile = {}
            question = self.content.profile_question(self._profile_field(session), lang)
            say = _join(prefix, self._t(session, "start_profile"), self._t(session, "profile_progress", n=1, total=8), question)
            return self._result(session, say, prompt=question)
        prompt = self._current_prompt(session)
        return self._result(session, _join(prefix, prompt), prompt=prompt)

    # ------------------------------------------------------------------ views
    def _result(
        self,
        session: Session,
        say: str,
        speech: str | None = None,
        *,
        prompt: str | None = None,
        options: list[dict[str, Any]] | None = None,
        input_override: dict[str, Any] | None = None,
        deleted: bool = False,
        ended: bool = False,
        listen: bool = True,
    ) -> TurnResult:
        if prompt is None:
            prompt = session.last_prompt or self._current_prompt(session)
        session.last_say = say
        session.last_prompt = prompt
        ui = {
            "state": session.state,
            "lang": session.lang,
            "rate": session.speech_rate,
            "caption": say,
            "prompt": prompt,
            "listen": listen,
            "progress": self._progress(session),
            "input": input_override if input_override is not None else self._input_for(session),
            "options": options if options is not None else self._options_for(session),
            "schemes": self._match_views(session),
            "selected_scheme": self._selected_scheme(session),
            "checklist": session.checklist,
            "form": self._form_ui(session),
            "review": self._review_entries(session) if session.state == "REVIEW" else [],
            "scan": {
                "attempts": session.scan_attempts,
                "checked": session.scan_checked,
                "used_ocr": session.scan_used_ocr,
                "source": session.scan_source,
            }
            if session.state in {"SCAN", "FILL", "REVIEW"}
            else None,
            "catalog": {
                **self.updates.status(session.lang),
                "entries": self.content.latest_changelog(session.lang, limit=3),
            },
            "updates": self.content.latest_changelog(session.lang, limit=3),
            "demo": session.demo,
            "deleted": deleted,
            "ended": ended or session.ended,
        }
        return TurnResult(
            say=say,
            speech=speech if speech is not None else say,
            state=session.state,
            lang=session.lang,
            rate=session.speech_rate,
            ui=ui,
            deleted=deleted,
            ended=ended or session.ended,
        )

    # --------------------------------------------------------- agent helpers
    def compose(
        self,
        session: Session,
        say: str,
        speech: str | None = None,
        *,
        prompt: str | None = None,
        options: list[dict[str, Any]] | None = None,
        input_override: dict[str, Any] | None = None,
        listen: bool = True,
    ) -> TurnResult:
        """Build a turn from agent-authored text without changing its facts."""
        return self._result(
            session,
            say,
            speech,
            prompt=prompt,
            options=options,
            input_override=input_override,
            listen=listen,
        )

    def resolve_scheme_name(self, text: str) -> str | None:
        """Resolve an id, local name, or close phrase to a bundled scheme."""
        raw = (text or "").strip()
        if not raw:
            return None
        if raw in self.content.schemes:
            return raw
        normalized = normalize_text(raw)
        if normalized in self.content.schemes:
            return normalized
        stop = {"card", "yojana", "yojna", "scheme", "plan", "the", "of", "for", "ka", "ki", "ke"}
        tokens = {token for token in normalized.split() if len(token) > 2 and token not in stop}
        best_id: str | None = None
        best_score = 0
        for scheme_id in self.content.scheme_order:
            scheme = self.content.scheme(scheme_id)
            names = [normalize_text(scheme_id), normalize_text(scheme_id.replace("_", " "))]
            for lang in LANGS:
                names.append(normalize_text(self.content.loc(scheme["name"], lang)))
            for name in names:
                if not name:
                    continue
                if name == normalized:
                    return scheme_id
                if len(name) >= 4 and name in normalized:
                    return scheme_id
                if len(normalized) >= 4 and normalized not in stop and normalized in name:
                    return scheme_id
                name_tokens = {
                    token for token in name.split() if len(token) > 2 and token not in stop
                }
                score = len(tokens & name_tokens)
                if score > best_score:
                    best_id, best_score = scheme_id, score
        return best_id if best_score >= 1 else None

    def field(self, session: Session, key: str) -> dict[str, Any]:
        """Return an authored field or a field read from a form photo."""
        field = session.photo_fields.get(key)
        if field is None:
            field = self.content.field(key)
        return dict(field, key=key)

    def ensure_form(
        self,
        session: Session,
        scheme_id: str,
        *,
        source: str = "agent",
        ocr_used: bool | None = None,
    ) -> dict[str, Any] | None:
        """Open a scheme's form without discarding answers to the same form."""
        if scheme_id not in self.content.schemes:
            return None
        scheme = self.content.scheme(scheme_id)
        form = self.content.form(scheme["form_id"])
        fields = list(form["fields"])
        same = (
            session.selected_scheme == scheme_id
            and session.form_id == scheme["form_id"]
            and session.form_fields == fields
        )
        session.selected_scheme = scheme_id
        session.form_id = scheme["form_id"]
        session.form_fields = fields
        if not same:
            session.answers = {}
            for form_field, profile_field in (
                ("age", "age"),
                ("gender", "gender"),
                ("income", "income"),
                ("family_size", "family_size"),
            ):
                if form_field in fields and session.profile.get(profile_field) is not None:
                    session.answers[form_field] = str(session.profile[profile_field])
        session.field_index = self._first_unanswered(session)
        session.field_failures = 0
        session.spell_mode = False
        session.scan_checked = True
        session.scan_source = source
        if ocr_used is not None:
            session.scan_used_ocr = bool(ocr_used)
        session.transition("FILL")
        return self.form_state(session)

    def ensure_generic_form(self, session: Session, *, source: str = "scan") -> dict[str, Any]:
        """Open the generic form when the scheme cannot be identified."""
        fields = list(self.content.form("generic")["fields"])
        same = session.form_id == "generic" and session.form_fields == fields
        session.selected_scheme = None
        session.checklist = None
        session.form_id = "generic"
        session.form_fields = fields
        if not same:
            session.answers = {}
            for form_field, profile_field in (
                ("age", "age"),
                ("gender", "gender"),
                ("income", "income"),
                ("family_size", "family_size"),
            ):
                if form_field in fields and session.profile.get(profile_field) is not None:
                    session.answers[form_field] = str(session.profile[profile_field])
        session.field_index = self._first_unanswered(session)
        session.field_failures = 0
        session.spell_mode = False
        session.scan_checked = True
        session.scan_source = source
        session.scan_used_ocr = True
        session.transition("FILL")
        return self.form_state(session)

    def ensure_photo_form(
        self, session: Session, analysis: dict[str, Any], *, source: str = "scan"
    ) -> dict[str, Any]:
        """Open a read-only guide built from lines actually visible in the photo.

        The app does not guess a scheme, copy a bundled checklist, or ask the
        user to speak answers here.  Every item comes from a printed line on the
        photographed form.  The user writes the answers on the paper; the app
        only explains what each line means and what belongs in it.
        """
        items = [
            item
            for item in (analysis.get("fields") or [])
            if isinstance(item, dict) and item.get("label")
        ][:15]
        session.selected_scheme = None
        session.checklist = None
        session.form_id = "photo"
        session.form_title = " ".join(str(analysis.get("title") or "").split())[:160]
        session.form_analysis = analysis
        session.photo_fields = {}
        session.form_fields = []
        for index, item in enumerate(items, start=1):
            key = f"photo_{index}"
            session.photo_fields[key] = self._photo_field(item)
            session.form_fields.append(key)
        session.answers = {}
        session.field_index = 0
        session.field_failures = 0
        session.spell_mode = False
        session.scan_checked = True
        session.scan_source = source
        session.scan_used_ocr = True
        session.transition("FILL")
        return self.form_state(session)

    def photo_scan_result(
        self, session: Session, analysis: dict[str, Any], *, source: str = "scan"
    ) -> TurnResult:
        """Explain the photographed form and its first printed line."""
        form = self.ensure_photo_form(session, analysis, source=source)
        total = int(form.get("total") or 0)
        parts = [self._t(session, "form_read_ok", n=total)]
        title = str(analysis.get("title") or "").strip()
        if title:
            parts.append(title + ".")
        summary = str(analysis.get("summary") or "").strip()
        if summary:
            parts.append(summary)
        parts.append(self._t(session, "photo_guide_yourself"))
        parts.append(self._photo_item_text(session))
        parts.append(self._t(session, "photo_guide_next_prompt"))
        return self._result(
            session,
            _join(*parts),
            prompt=self._t(session, "photo_guide_next_prompt"),
            options=self._photo_guide_options(session),
            input_override=self._photo_guide_input(session),
        )

    def _photo_item_text(self, session: Session, index: int | None = None) -> str:
        """Speak one photographed line: what it says, means and expects."""
        if not session.form_fields:
            return self._t(session, "photo_guide_empty")
        position = session.field_index if index is None else index
        position = max(0, min(position, len(session.form_fields) - 1))
        field = self.field(session, session.form_fields[position])
        parts = [
            self.content.loc(field["question"], session.lang),
            self.content.loc(field["explain"], session.lang),
        ]
        if field.get("filled"):
            parts.append(self._t(session, "photo_guide_already"))
        return _join(*parts)

    def _handle_photo_guide(self, session: Session, text: str) -> TurnResult:
        """Never save spoken words as form answers during a photo guide."""
        say = _join(
            self._t(session, "photo_guide_not_saved"),
            self._photo_item_text(session),
            self._t(session, "photo_guide_next_prompt"),
        )
        return self._result(
            session,
            say,
            prompt=self._t(session, "photo_guide_next_prompt"),
            options=self._photo_guide_options(session),
            input_override=self._photo_guide_input(session),
        )

    def _repeat_photo_item(self, session: Session, *, detailed: bool = False) -> TurnResult:
        say = _join(
            self._photo_item_text(session),
            self._t(session, "photo_guide_next_prompt"),
        )
        return self._result(
            session,
            say,
            prompt=self._t(session, "photo_guide_next_prompt"),
            options=self._photo_guide_options(session),
            input_override=self._photo_guide_input(session),
        )

    def _next_photo_item(self, session: Session) -> TurnResult:
        if not session.form_fields:
            return self._result(
                session,
                self._t(session, "photo_guide_empty"),
                prompt=self._t(session, "photo_guide_empty"),
            )
        if session.field_index + 1 >= len(session.form_fields):
            session.field_index = len(session.form_fields) - 1
            say = self._t(session, "photo_guide_done")
            notes = str((session.form_analysis or {}).get("notes") or "").strip()
            if notes:
                say = _join(say, self._t(session, "photo_guide_notes", notes=notes))
            return self._result(
                session,
                say,
                prompt=self._t(session, "photo_guide_done"),
                options=self._photo_guide_options(session, done=True),
                input_override=self._photo_guide_input(session),
            )
        session.field_index += 1
        say = _join(
            self._t(session, "photo_guide_next"),
            self._photo_item_text(session),
            self._t(session, "photo_guide_next_prompt"),
        )
        return self._result(
            session,
            say,
            prompt=self._t(session, "photo_guide_next_prompt"),
            options=self._photo_guide_options(session),
            input_override=self._photo_guide_input(session),
        )

    @staticmethod
    def _photo_guide_input(session: Session) -> dict[str, Any]:
        return {"mode": "actions", "keypad": False, "options": []}

    def _photo_guide_options(
        self, session: Session, *, done: bool = False
    ) -> list[dict[str, Any]]:
        options = [
            {
                "label": self._t(session, "photo_guide_button_next"),
                "kind": "say",
                "value": self._t(session, "photo_guide_cmd_next"),
            },
            {
                "label": self._t(session, "photo_guide_button_meaning"),
                "kind": "say",
                "value": self._t(session, "photo_guide_cmd_meaning"),
            },
            {
                "label": self._t(session, "photo_guide_button_repeat"),
                "kind": "say",
                "value": self._t(session, "photo_guide_cmd_repeat"),
            },
        ]
        if done or session.field_index > 0:
            options.append(
                {
                    "label": self._t(session, "photo_guide_button_back"),
                    "kind": "action",
                    "action": {"type": "back"},
                }
            )
        return options

    def _photo_field(self, item: dict[str, Any]) -> dict[str, Any]:
        """Turn one photographed line into a safe explanation, not an answer."""
        label = " ".join(str(item.get("label") or "").split())[:120]
        meaning = " ".join(str(item.get("plain") or "").split())[:200] or label
        expected = " ".join(str(item.get("expected") or "").split())[:200]
        canonical = self._canonical_photo_field(f"{label} {meaning}")
        base = dict(self.content.field(canonical)) if canonical else {}
        definition = {
            key: value
            for key, value in base.items()
            if key not in {"label", "question", "explain", "example"}
        }
        definition["type"] = "guide"
        definition["sensitive"] = bool(base.get("sensitive", False))
        definition["spellable"] = False
        definition["label"] = label
        # The OCR text itself cannot be translated safely, so every language
        # keeps the printed wording.  Only the spoken scaffolding is localized.
        definition["meaning"] = {code: meaning for code in LANGS}
        expected_by_lang = {
            code: expected or self.content.t(code, "photo_guide_expected_default")
            for code in LANGS
        }
        definition["expected"] = expected_by_lang
        definition["question"] = {
            code: self.content.t(
                code, "photo_guide_line", label=label, meaning=meaning
            )
            for code in LANGS
        }
        definition["explain"] = {
            code: self.content.t(
                code, "photo_guide_expected", expected=expected_by_lang[code]
            )
            for code in LANGS
        }
        definition["example"] = expected_by_lang
        definition["filled"] = item.get("filled") is True
        definition["required"] = item.get("required") is True
        definition["source"] = "photo"
        return definition

    @staticmethod
    def _canonical_photo_field(text: str) -> str | None:
        """Reuse validation only when the photographed label is unambiguous."""
        raw = text.lower()
        normalized = normalize_text(text)
        hints: tuple[tuple[str, tuple[str, ...]], ...] = (
            ("aadhaar", ("aadhaar", "aadhar", "आधार", "আধার", "ஆதார்", "ఆధార్")),
            ("mobile", ("mobile", "phone", "मोबाइल", "मोबाईल", "ফোন", "மொபைல்", "ఫోన్")),
            ("bank_account", ("account no", "account number", "bank account", "खाता", "ব্যাংক অ্যাকাউন্ট", "வங்கி கணக்கு", "బ్యాంకు ఖాతా")),
            ("ifsc", ("ifsc",)),
            ("age", ("age", "उम्र", "वय", "বয়স", "வயது", "వయసు")),
            ("gender", ("gender", "लिंग", "লিঙ্গ", "பாலினம்", "లింగం")),
            ("father_name", ("father", "husband", "पिता", "पति", "वडील", "বাবা", "স্বামী", "தந்தை", "கணவர்", "తండ్రి", "భర్త")),
            ("full_name", ("full name", "applicant name", "नाम", "नाव", "নাম", "பெயர்", "పేరు")),
            ("address", ("address", "पता", "पत्ता", "ঠিকানা", "முகவரி", "చిరునామా")),
            ("occupation", ("occupation", "व्यवसाय", "पेशा", "পেশা", "தொழில்", "వృత్తి")),
            ("income", ("income", "आय", "उत्पन्न", "আয়", "வருமானம்", "ఆదాయం")),
        )
        for key, words in hints:
            if any(word in raw or word in normalized for word in words):
                return key
        return None

    def form_state(self, session: Session) -> dict[str, Any]:
        """A compact, masked view of the form for agent tools and the UI."""
        if not session.form_fields and session.form_id != "photo":
            return {"has_form": False}
        is_photo = session.form_id == "photo"
        current = self._current_field(session) if session.state == "FILL" else None
        fields: list[dict[str, Any]] = []
        for key in session.form_fields:
            field = self.field(session, key)
            filled = bool(field.get("filled")) if is_photo else key in session.answers
            item = {
                "key": key,
                "label": self.content.loc(field["label"], session.lang),
                "question": self.content.loc(field["question"], session.lang),
                "explain": self.content.loc(field["explain"], session.lang),
                "type": field["type"],
                "sensitive": bool(field.get("sensitive")),
                "filled": filled,
                "value": (
                    ""
                    if is_photo
                    else (
                        self._display_answer(field, session.answers[key], session.lang)
                        if filled
                        else ""
                    )
                ),
                "example": "" if filled and not is_photo else self._field_example(field),
            }
            if is_photo:
                item["meaning"] = self.content.loc(field["meaning"], session.lang)
                item["expected"] = self.content.loc(field["expected"], session.lang)
                item["required"] = bool(field.get("required"))
            fields.append(item)
        scheme_name = ""
        if session.selected_scheme:
            scheme_name = self.content.loc(
                self.content.scheme(session.selected_scheme)["name"], session.lang
            )
        current_view = None
        if current:
            current_view = {
                "key": current["key"],
                "label": self.content.loc(current["label"], session.lang),
                "question": self.content.loc(current["question"], session.lang),
                "explain": self.content.loc(current["explain"], session.lang),
                "type": current["type"],
                "sensitive": bool(current.get("sensitive")),
                "example": self._field_example(current),
            }
            if is_photo:
                current_view["meaning"] = self.content.loc(current["meaning"], session.lang)
                current_view["expected"] = self.content.loc(current["expected"], session.lang)
                current_view["filled"] = bool(current.get("filled"))
                current_view["required"] = bool(current.get("required"))
        return {
            "has_form": True,
            "scheme_id": session.selected_scheme,
            "scheme_name": scheme_name,
            "form_id": session.form_id,
            "form_title": session.form_title,
            "total": len(fields),
            "filled": 0 if is_photo else sum(1 for item in fields if item["filled"]),
            "remaining": len(fields) if is_photo else sum(1 for item in fields if not item["filled"]),
            "read_only": is_photo,
            "guide_index": min(session.field_index + 1, len(fields)) if is_photo else 0,
            "current": current_view,
            "fields": fields,
        }

    def save_form_answer(self, session: Session, key: str, value: str) -> dict[str, Any]:
        """Parse and save one answer, returning only masked values."""
        if session.form_id == "photo":
            return {"ok": False, "error": "photo_guide_read_only"}
        key = (key or "").strip()
        if not key:
            return {"ok": False, "error": "field_required"}
        if key not in session.form_fields:
            resolved = self._match_form_field(session, key)
            if resolved is None:
                return {
                    "ok": False,
                    "error": "unknown_field",
                    "fields": [
                        self.content.loc(self.field(session, item)["label"], session.lang)
                        for item in session.form_fields
                    ],
                }
            key = resolved
        field = self.field(session, key)
        parsed, _display, _speech, error_key, error_params = self._parse_field_value(
            session, field, value or ""
        )
        if parsed is None:
            return {
                "ok": False,
                "key": key,
                "error": self._t(
                    session, error_key or "field_invalid_generic", **error_params
                ),
                "question": self.content.loc(field["question"], session.lang),
                "example": self._field_example(field),
            }
        session.answers[key] = parsed
        session.field_failures = 0
        session.spell_mode = False
        session.field_index = self._first_unanswered(session)
        remaining = sum(1 for item in session.form_fields if item not in session.answers)
        current = self._current_field(session) if remaining else None
        return {
            "ok": True,
            "key": key,
            "label": self.content.loc(field["label"], session.lang),
            "saved": self._display_answer(field, parsed, session.lang),
            "sensitive": bool(field.get("sensitive")),
            "remaining": remaining,
            "done": remaining == 0,
            "next": (
                {
                    "key": current["key"],
                    "label": self.content.loc(current["label"], session.lang),
                    "question": self.content.loc(current["question"], session.lang),
                    "example": self._field_example(current),
                }
                if current
                else None
            ),
        }

    def _match_form_field(self, session: Session, text: str) -> str | None:
        normalized = normalize_text(text)
        if not normalized:
            return None
        for key in session.form_fields:
            if normalize_text(key) == normalized:
                return key
            field = self.field(session, key)
            for lang in LANGS:
                label = normalize_text(self.content.loc(field["label"], lang))
                if label and label == normalized:
                    return key
        for key in session.form_fields:
            field = self.field(session, key)
            for lang in LANGS:
                label = normalize_text(self.content.loc(field["label"], lang))
                if label and (label in normalized or normalized in label):
                    return key
        return None

    def review_form(self, session: Session) -> dict[str, Any]:
        if session.form_id == "photo":
            return {"ok": True, "read_only": True, "entries": []}
        if not session.form_fields:
            return {"ok": False, "error": "no_form"}
        session.transition("REVIEW")
        return {
            "ok": True,
            "total": len(session.form_fields),
            "entries": self._review_entries(session),
            "notice": self._t(session, "review_submit"),
        }

    def _current_prompt(self, session: Session) -> str:
        if session.state == "PROFILE":
            return self.content.profile_question(self._profile_field(session), session.lang)
        if session.state in {"MATCH", "EXPLAIN"}:
            return self._t(session, "more_or_apply")
        if session.state == "CHECKLIST":
            return self._t(session, "scan_cta")
        if session.state == "SCAN":
            return self._t(session, "scan_prompt")
        if session.state == "FILL":
            if session.form_id == "photo":
                return self._t(session, "photo_guide_next_prompt")
            return self._field_question(session)
        if session.state == "REVIEW":
            return self._t(session, "ask_more")
        return self._t(session, "language_question")

    def _progress(self, session: Session) -> dict[str, int] | None:
        if session.state == "PROFILE":
            return {"n": session.profile_index + 1, "total": len(self.content.profile["order"])}
        if session.state in {"FILL", "REVIEW"} and session.form_fields:
            if session.form_id == "photo":
                return {
                    "n": min(session.field_index + 1, len(session.form_fields)),
                    "total": len(session.form_fields),
                }
            return {"n": min(session.field_index + 1, len(session.form_fields)), "total": len(session.form_fields)}
        return None

    def _input_for(self, session: Session) -> dict[str, Any]:
        if session.state == "GREET":
            return self._language_input(session)
        if session.state == "PROFILE":
            field = self._profile_field(session)
            if field in {"age", "income", "family_size"}:
                return {"mode": "number", "keypad": True, "options": []}
            if field in {"state", "work_type"}:
                return {"mode": "choice", "keypad": False, "options": self._profile_options(session, field)}
            return {"mode": "yesno", "keypad": False, "options": self._yes_no_options(session)}
        if session.state == "FILL":
            if session.form_id == "photo":
                return self._photo_guide_input(session)
            field = self._current_field(session)
            if field:
                return self._field_input(session, field)
        if session.state == "SCAN":
            return {"mode": "scan", "keypad": False, "options": []}
        if session.state in {"MATCH", "EXPLAIN", "CHECKLIST", "REVIEW"}:
            return {"mode": "actions", "keypad": False, "options": []}
        return {"mode": "text", "keypad": False, "options": []}

    def _options_for(self, session: Session) -> list[dict[str, Any]]:
        if session.state == "GREET":
            return self._greet_options(session)
        if session.state == "PROFILE":
            field = self._profile_field(session)
            if field in {"state", "work_type"}:
                return self._profile_options(session, field)
            if field.startswith("has_"):
                return self._yes_no_options(session)
            return []
        if session.state in {"MATCH", "EXPLAIN"}:
            return self._scheme_options(session)
        if session.state == "CHECKLIST":
            return self._checklist_options(session)
        if session.state == "SCAN":
            return self._scan_options(session)
        if session.state == "FILL":
            if session.form_id == "photo":
                return self._photo_guide_options(session)
            field = self._current_field(session)
            return self._field_options(session, field) if field else []
        if session.state == "REVIEW":
            return self._review_options(session)
        return []

    def _language_input(self, session: Session) -> dict[str, Any]:
        return {"mode": "language", "keypad": False, "options": self._language_options(session)}

    def _language_options(self, session: Session) -> list[dict[str, Any]]:
        return [
            {"label": meta["name"], "kind": "language", "action": {"type": "language", "lang": code}}
            for code, meta in self.content.lexicon["languages"].items()
            if code in LANGS
        ]

    def _greet_options(self, session: Session) -> list[dict[str, Any]]:
        return [
            *self._language_options(session),
            {"label": self._t(session, "demo_hint"), "kind": "demo", "action": {"type": "demo"}},
        ]

    def _profile_options(self, session: Session, field: str) -> list[dict[str, Any]]:
        if field == "state":
            options = []
            for code in COMMON_STATES:
                state = self.content.state_by_code(code)
                if state:
                    options.append({"label": state["name"], "kind": "say", "value": code})
            return options
        if field == "work_type":
            return [
                {"label": self.content.work_name(code, session.lang), "kind": "say", "value": code}
                for code in self.content.lexicon["work"]
            ]
        return []

    def _yes_no_options(self, session: Session) -> list[dict[str, Any]]:
        return [
            {"label": self._t(session, "yes"), "kind": "say", "value": self._t(session, "yes")},
            {"label": self._t(session, "no"), "kind": "say", "value": self._t(session, "no")},
        ]

    def _scheme_options(self, session: Session, *, include_apply: bool = True) -> list[dict[str, Any]]:
        options: list[dict[str, Any]] = []
        if include_apply:
            options.append({"label": self._t(session, "apply"), "kind": "say", "value": self._t(session, "apply")})
        options.append({"label": self._t(session, "more"), "kind": "say", "value": self._t(session, "more")})
        options.append({"label": self._t(session, "ask_updates"), "kind": "say", "value": self._t(session, "latest_schemes")})
        return options

    def _checklist_options(self, session: Session) -> list[dict[str, Any]]:
        return [
            {"label": self._t(session, "scan_cta"), "kind": "scan", "action": {"type": "scan"}},
            {"label": self._t(session, "guide_cta"), "kind": "guide", "action": {"type": "guide"}},
            {"label": self._t(session, "previous"), "kind": "say", "value": self._t(session, "previous")},
            {"label": self._t(session, "ask_updates"), "kind": "say", "value": self._t(session, "latest_schemes")},
        ]

    def _scan_options(self, session: Session) -> list[dict[str, Any]]:
        return [
            {"label": self._t(session, "scan_cta"), "kind": "scan", "action": {"type": "scan"}},
            {"label": self._t(session, "guide_cta"), "kind": "guide", "action": {"type": "guide"}},
            {"label": self._t(session, "previous"), "kind": "say", "value": self._t(session, "previous")},
        ]

    def _review_options(self, session: Session) -> list[dict[str, Any]]:
        return [
            {"label": self._t(session, "start_over"), "kind": "start_over", "action": {"type": "start_over"}},
            {"label": self._t(session, "delete_data"), "kind": "delete", "action": {"type": "delete"}},
            {"label": self._t(session, "ask_updates"), "kind": "say", "value": self._t(session, "latest_schemes")},
        ]

    def _fallback_options(self, session: Session) -> list[dict[str, Any]]:
        if session.state == "PROFILE":
            field = self._profile_field(session)
            return self._profile_options(session, field) if field in {"state", "work_type"} else self._yes_no_options(session)
        if session.state == "FILL":
            if session.form_id == "photo":
                return self._photo_guide_options(session)
            field = self._current_field(session)
            return self._field_options(session, field) if field else []
        return self._options_for(session)

    def _field_input(self, session: Session, field: dict[str, Any]) -> dict[str, Any]:
        field_type = field.get("type", "text")
        if field_type in {"number", "decimal", "digits"}:
            return {"mode": "number", "keypad": True, "options": []}
        if field_type == "choice":
            return {"mode": "choice", "keypad": False, "options": self._field_options(session, field)}
        if field_type == "yesno":
            return {"mode": "yesno", "keypad": False, "options": self._field_options(session, field)}
        return {
            "mode": "text",
            "keypad": False,
            "spell": bool(field.get("spellable")),
            "options": [],
        }

    def _field_options(self, session: Session, field: dict[str, Any]) -> list[dict[str, Any]]:
        if field.get("type") == "choice":
            return [
                {"label": self.content.loc(label, session.lang), "kind": "say", "value": code}
                for code, label in field.get("options", {}).items()
            ]
        if field.get("type") == "yesno":
            return self._yes_no_options(session)
        return []

    def _field_question(self, session: Session) -> str:
        field = self._current_field(session)
        return self.content.loc(field["question"], session.lang) if field else ""

    def _field_example(self, field: dict[str, Any]) -> str:
        example = field.get("example")
        if isinstance(example, dict):
            return self.content.loc(example, "hi")
        if isinstance(example, list) and example:
            return str(example[0])
        if field.get("type") == "name":
            return "Sunita Devi"
        if field.get("type") in {"number", "decimal", "digits"}:
            return "8000"
        return "Sunita Devi"

    def _current_field(self, session: Session) -> dict[str, Any] | None:
        if not session.form_fields:
            return None
        if session.field_index < 0 or session.field_index >= len(session.form_fields):
            return None
        key = session.form_fields[session.field_index]
        return self.field(session, key)

    def _first_unanswered(self, session: Session) -> int:
        for index, key in enumerate(session.form_fields):
            if key not in session.answers:
                return index
        return len(session.form_fields)

    def _previous_answered_index(self, session: Session) -> int | None:
        """Find the field before the current one that can be revisited."""
        index = session.field_index - 1
        while index >= 0:
            if session.form_fields[index] in session.answers:
                return index
            index -= 1
        return None

    def _last_answered_index(self, session: Session) -> int:
        for index in range(len(session.form_fields) - 1, -1, -1):
            if session.form_fields[index] in session.answers:
                return index
        return max(0, len(session.form_fields) - 1)

    def _raw_match(self, match: Match) -> dict[str, Any]:
        return {
            "scheme_id": match.scheme_id,
            "status": match.status,
            "score": match.score,
            "reasons": match.reasons,
            "missing_docs": match.missing_docs,
        }

    def _match_object(self, raw: dict[str, Any]) -> Match:
        return Match(
            scheme_id=raw["scheme_id"],
            status=raw["status"],
            score=raw["score"],
            reasons=raw.get("reasons", []),
            missing_docs=raw.get("missing_docs", []),
        )

    def _match_view(self, session: Session, index: int) -> dict[str, Any]:
        raw = session.matches[index]
        return self._match_object(raw).as_dict(self.content, session.lang)

    def _match_views(self, session: Session) -> list[dict[str, Any]]:
        return [self._match_view(session, index) for index in range(len(session.matches))]

    def _selected_scheme(self, session: Session) -> dict[str, Any] | None:
        if not session.selected_scheme or session.selected_scheme not in self.content.schemes:
            return None
        return self.content.scheme_summary(self.content.scheme(session.selected_scheme), session.lang)

    def _scheme_explanation_text(self, session: Session, index: int) -> tuple[str, str]:
        view = self._match_view(session, index)
        scheme = self.content.scheme(view["id"])
        reason = " ".join(view["reasons"]) or self._t(session, "reason_default")
        template = "scheme_explain" if view["status"] == "eligible" else "scheme_explain_maybe"
        say = self._t(session, template, name=view["name"], benefit=view["benefit"], reason=reason)
        # Keep the spoken text in one script.  The bundled benefit_speech
        # values are romanised and make native TTS voices garble Hindi; expand
        # the localized amount into words instead.
        speech_benefit = amount_to_speech(view["benefit"], session.lang)
        speech = self._t(session, template, name=view["name"], benefit=speech_benefit, reason=reason)
        return say, speech

    def _profile_summary(self, session: Session) -> str:
        profile = session.profile
        state = self.content.state_by_code(str(profile.get("state", "")))
        state_name = state["name"] if state else str(profile.get("state", ""))
        work = self.content.work_name(str(profile.get("work_type", "")), session.lang)
        return self._t(
            session,
            "profile_summary",
            age=profile.get("age", ""),
            state=state_name,
            work=work,
        )

    def _form_ui(self, session: Session) -> dict[str, Any] | None:
        if session.state not in {"FILL", "REVIEW"} or (
            not session.form_fields and session.form_id != "photo"
        ):
            return None
        is_photo = session.form_id == "photo"
        scheme_name = ""
        if session.selected_scheme:
            scheme_name = self.content.loc(self.content.scheme(session.selected_scheme)["name"], session.lang)
        current = self._current_field(session) if session.state == "FILL" else None
        saved = []
        for key in session.form_fields:
            if key not in session.answers:
                continue
            field = self.field(session, key)
            saved.append(
                {
                    "key": key,
                    "label": self.content.loc(field["label"], session.lang),
                    "value": self._display_answer(field, session.answers[key], session.lang),
                    "sensitive": bool(field.get("sensitive")),
                }
            )
        ocr = None
        if session.form_analysis:
            analysis = session.form_analysis
            ocr = {
                "title": analysis.get("title", ""),
                "form_type": analysis.get("form_type", ""),
                "service": analysis.get("service", ""),
                "summary": analysis.get("summary", ""),
                "notes": analysis.get("notes", ""),
                "fields": [
                    {
                        "label": item.get("plain") or item.get("label", ""),
                        "meaning": item.get("plain") or item.get("label", ""),
                        "expected": item.get("expected", ""),
                        "original": item.get("label", ""),
                        "filled": bool(item.get("filled")),
                        "required": bool(item.get("required")),
                    }
                    for item in (analysis.get("fields") or [])[:12]
                    if item.get("label")
                ],
            }
        if is_photo:
            title = session.form_title or self._t(session, "form_guide_title")
        elif scheme_name:
            title = self._t(session, "form_title", name=scheme_name)
        else:
            title = self._t(session, "form_guide_title")
        current_ui = None
        if current:
            current_ui = {
                "key": current["key"],
                "label": self.content.loc(current["label"], session.lang),
                "question": self.content.loc(current["question"], session.lang),
                "explain": self.content.loc(current["explain"], session.lang),
                "type": current["type"],
                "sensitive": bool(current.get("sensitive")),
                "options": (
                    self._photo_guide_options(session) if is_photo else self._field_options(session, current)
                ),
            }
            if is_photo:
                current_ui["meaning"] = self.content.loc(current["meaning"], session.lang)
                current_ui["expected"] = self.content.loc(current["expected"], session.lang)
                current_ui["filled"] = bool(current.get("filled"))
                current_ui["required"] = bool(current.get("required"))
        return {
            "id": session.form_id,
            "title": title,
            "total": len(session.form_fields),
            "index": min(session.field_index + 1, len(session.form_fields)),
            "remaining": (
                len(session.form_fields)
                if is_photo
                else sum(1 for key in session.form_fields if key not in session.answers)
            ),
            "read_only": is_photo,
            "current": current_ui,
            "saved": saved,
            "source": session.scan_source,
            "ocr": ocr,
        }

    def _review_entries(self, session: Session) -> list[dict[str, Any]]:
        entries = []
        for key in session.form_fields:
            if key not in session.answers:
                continue
            field = self.field(session, key)
            entries.append(
                {
                    "key": key,
                    "label": self.content.loc(field["label"], session.lang),
                    "value": self._display_answer(field, session.answers[key], session.lang),
                    "sensitive": bool(field.get("sensitive")),
                }
            )
        return entries

    def _display_answer(self, field: dict[str, Any], value: str, lang: str) -> str:
        if field.get("sensitive"):
            if field.get("type") == "digits":
                return mask_number(value, field.get("mask", "account"))
            if field.get("type") == "text":
                return mask_number(value, field.get("mask", "account"))
        if field.get("type") == "choice" and value in field.get("options", {}):
            return self.content.loc(field["options"][value], lang)
        if field.get("type") == "yesno":
            return self.content.t(lang, "yes" if value == "yes" else "no")
        return value

    # ----------------------------------------------------------------- delete
    def _delete(self, session: Session) -> TurnResult:
        session.ended = True
        session.transition("GREET")
        self.store.delete(session.id)
        return self._result(
            session,
            _join(self._t(session, "data_deleted"), self._t(session, "bye")),
            prompt=self._t(session, "home_prompt"),
            options=[],
            deleted=True,
            ended=True,
        )

    def _bye(self, session: Session) -> TurnResult:
        session.ended = True
        self.store.delete(session.id)
        return self._result(
            session,
            self._t(session, "bye"),
            prompt=self._t(session, "home_prompt"),
            options=[],
            deleted=True,
            ended=True,
        )

    def _t(self, session: Session, key: str, **kwargs: Any) -> str:
        return self.content.t(session.lang, key, **kwargs)
