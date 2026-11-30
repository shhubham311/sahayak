"""LLM providers for the conversational agent.

Both providers receive the same neutral transcript and tool declarations, so
the agent loop, tools and safety rules are identical whether it runs on Gemini
or on a local open-source model through Ollama.

Neutral message shapes::

    {"role": "user", "text": "..."}
    {"role": "assistant", "text": "...", "tool_calls": [{"name": ..., "args": {...}}]}
    {"role": "tool", "name": "...", "result": {...}}
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

from .config import Settings

logger = logging.getLogger(__name__)


class AgentLLMError(RuntimeError):
    """Raised when the conversational model cannot return a usable reply."""


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMReply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw_parts: list[dict[str, Any]] | None = None


class BaseProvider:
    name = "base"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def model(self) -> str:
        raise NotImplementedError

    def chat(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMReply:
        raise NotImplementedError


_TYPE_MAP = {
    "object": "OBJECT",
    "string": "STRING",
    "number": "NUMBER",
    "integer": "INTEGER",
    "boolean": "BOOLEAN",
    "array": "ARRAY",
}


def _gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Convert JSON Schema to the OpenAPI subset Gemini accepts."""
    converted: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "additionalProperties":
            continue
        if key == "type" and isinstance(value, str):
            converted[key] = _TYPE_MAP.get(value, value.upper())
        elif key == "properties" and isinstance(value, dict):
            converted[key] = {
                name: _gemini_schema(prop) for name, prop in value.items()
            }
        elif key == "items" and isinstance(value, dict):
            converted[key] = _gemini_schema(value)
        else:
            converted[key] = value
    return converted


class GeminiProvider(BaseProvider):
    name = "gemini"

    @property
    def model(self) -> str:
        return self.settings.agent_model or self.settings.gemini_model

    def chat(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMReply:
        contents: list[dict[str, Any]] = []
        for message in messages:
            role = message.get("role")
            if role == "user":
                contents.append(
                    {"role": "user", "parts": [{"text": str(message.get("text") or "")}]}
                )
            elif role == "assistant":
                raw_parts = message.get("parts")
                if isinstance(raw_parts, list) and raw_parts:
                    parts = raw_parts
                else:
                    parts = []
                    if message.get("text"):
                        parts.append({"text": message["text"]})
                    for call in message.get("tool_calls") or []:
                        parts.append(
                            {
                                "functionCall": {
                                    "name": call.get("name", ""),
                                    "args": call.get("args") or {},
                                }
                            }
                        )
                if parts:
                    contents.append({"role": "model", "parts": parts})
            elif role == "tool":
                part = {
                    "functionResponse": {
                        "name": message.get("name", ""),
                        "response": {"result": message.get("result")},
                    }
                }
                if contents and contents[-1].get("_tool_batch"):
                    contents[-1]["parts"].append(part)
                else:
                    contents.append(
                        {"role": "user", "parts": [part], "_tool_batch": True}
                    )
        for content in contents:
            content.pop("_tool_batch", None)

        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": contents,
            "generationConfig": {
                "temperature": 0.65,
                "maxOutputTokens": 640,
            },
        }
        if tools:
            payload["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": tool["name"],
                            "description": tool["description"],
                            "parameters": _gemini_schema(tool["parameters"]),
                        }
                        for tool in tools
                    ]
                }
            ]

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        try:
            response = httpx.post(
                url,
                params={"key": self.settings.gemini_api_key},
                json=payload,
                timeout=self.settings.agent_timeout_seconds,
            )
            response.raise_for_status()
            body = response.json()
        except httpx.TimeoutException as exc:
            raise AgentLLMError("agent_timeout") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise AgentLLMError("agent_request_failed") from exc

        try:
            parts = body["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AgentLLMError("agent_invalid_response") from exc

        text = "".join(
            str(part.get("text", ""))
            for part in parts
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        ).strip()
        calls: list[ToolCall] = []
        for part in parts:
            if not isinstance(part, dict):
                continue
            call = part.get("functionCall")
            if not isinstance(call, dict) or not call.get("name"):
                continue
            args = call.get("args") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            if not isinstance(args, dict):
                args = {}
            calls.append(ToolCall(name=str(call["name"]), args=args))

        if not text and not calls:
            raise AgentLLMError("agent_empty_response")
        return LLMReply(text=text, tool_calls=calls, raw_parts=parts)


class OllamaProvider(BaseProvider):
    name = "ollama"

    @property
    def model(self) -> str:
        return self.settings.agent_model or self.settings.ollama_model

    def chat(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMReply:
        wire: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for message in messages:
            role = message.get("role")
            if role == "user":
                wire.append(
                    {"role": "user", "content": str(message.get("text") or "")}
                )
            elif role == "assistant":
                item: dict[str, Any] = {
                    "role": "assistant",
                    "content": str(message.get("text") or ""),
                }
                if message.get("tool_calls"):
                    item["tool_calls"] = [
                        {
                            "function": {
                                "name": call.get("name", ""),
                                "arguments": call.get("args") or {},
                            }
                        }
                        for call in message["tool_calls"]
                    ]
                wire.append(item)
            elif role == "tool":
                wire.append(
                    {
                        "role": "tool",
                        "tool_name": message.get("name", ""),
                        "content": json.dumps(
                            message.get("result"), ensure_ascii=False
                        ),
                    }
                )

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": wire,
            "stream": False,
            "options": {"temperature": 0.65, "num_predict": 640},
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool["name"],
                        "description": tool["description"],
                        "parameters": tool["parameters"],
                    },
                }
                for tool in tools
            ]

        try:
            response = httpx.post(
                f"{self.settings.ollama_base_url}/api/chat",
                json=payload,
                timeout=self.settings.ollama_timeout_seconds,
            )
            response.raise_for_status()
            body = response.json()
        except httpx.TimeoutException as exc:
            raise AgentLLMError("agent_timeout") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise AgentLLMError("agent_request_failed") from exc

        message = body.get("message") or {}
        text = str(message.get("content") or "").strip()
        calls: list[ToolCall] = []
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            name = function.get("name")
            if not name:
                continue
            args = function.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            if not isinstance(args, dict):
                args = {}
            calls.append(ToolCall(name=str(name), args=args))

        if not text and not calls:
            raise AgentLLMError("agent_empty_response")
        return LLMReply(text=text, tool_calls=calls)


def build_provider(
    settings: Settings, provider: str | None = None
) -> BaseProvider | None:
    name = (provider or settings.agent_provider_name).strip().lower()
    if name == "gemini":
        return GeminiProvider(settings) if settings.gemini_configured else None
    if name == "ollama":
        return OllamaProvider(settings)
    return None
