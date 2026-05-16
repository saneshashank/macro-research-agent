"""
LLM Gateway — Anthropic API wrapper with reasoning budget and structured output.

Two modes:
  structured_call()  — forced JSON output validated by a Pydantic schema
  agent_call()       — free-form tool-use loop (returns raw text + tool calls)

Reasoning budget maps to extended thinking token budgets:
  off    → no extended thinking
  low    → 2 000 budget tokens
  medium → 8 000 budget tokens
  high   → 16 000 budget tokens
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Literal, Type, TypeVar

import anthropic
from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()

T = TypeVar("T", bound=BaseModel)

REASONING_BUDGET: dict[str, int] = {
    "low": 2_000,
    "medium": 8_000,
    "high": 16_000,
}

DEFAULT_MODEL = "claude-sonnet-4-6"


class GatewayResponse(BaseModel):
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    cached: bool = False


class Gateway:
    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        api_key: str | None = None,
    ) -> None:
        self.model = model
        self.client = anthropic.Anthropic(
            api_key=api_key or os.environ["ANTHROPIC_API_KEY"]
        )

    def structured_call(
        self,
        messages: list[dict],
        system: str,
        output_model: Type[T],
        reasoning: Literal["off", "low", "medium", "high"] = "off",
        cache_system: bool = True,
    ) -> T:
        """
        Call the LLM and return a validated Pydantic model instance.

        Uses forced tool-use to guarantee JSON output matching the schema.
        Falls back to text extraction + manual parsing if tool-use fails.
        """
        schema = output_model.model_json_schema()

        system_blocks: list[dict] = [{"type": "text", "text": system}]
        if cache_system:
            system_blocks[0]["cache_control"] = {"type": "ephemeral"}

        tools = [
            {
                "name": "submit_result",
                "description": (
                    "Submit the final structured analysis result. "
                    "You MUST call this tool with your complete answer."
                ),
                "input_schema": schema,
            }
        ]

        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": 8192,
            "system": system_blocks,
            "tools": tools,
            "tool_choice": {"type": "tool", "name": "submit_result"},
            "messages": messages,
        }

        if reasoning != "off":
            budget = REASONING_BUDGET[reasoning]
            kwargs["thinking"] = {"type": "enabled", "budget_tokens": budget}
            # max_tokens must exceed budget_tokens
            kwargs["max_tokens"] = max(8192, budget + 4096)
            # thinking + tool_choice simultaneously is not supported on all versions;
            # fall back to text-mode if it fails
            try:
                response = self.client.messages.create(**kwargs)
            except anthropic.BadRequestError:
                kwargs.pop("thinking")
                kwargs.pop("tool_choice")
                kwargs.pop("tools")
                kwargs["max_tokens"] = 8192
                kwargs["system"] = system + (
                    f"\n\nRespond with ONLY valid JSON matching this schema:\n"
                    f"{json.dumps(schema, indent=2)}\n"
                    f"No text before or after the JSON."
                )
                response = self.client.messages.create(**kwargs)
                return self._extract_json(response, output_model)
        else:
            response = self.client.messages.create(**kwargs)

        return self._extract_tool_result(response, output_model)

    def _extract_tool_result(self, response: Any, output_model: Type[T]) -> T:
        for block in response.content:
            if getattr(block, "type", None) == "tool_use" and block.name == "submit_result":
                return output_model.model_validate(block.input)
        # Fallback: extract from text
        return self._extract_json(response, output_model)

    def _extract_json(self, response: Any, output_model: Type[T]) -> T:
        text = ""
        for block in response.content:
            if getattr(block, "type", None) == "text":
                text = block.text
                break
        # Strip markdown code fences if present
        text = re.sub(r"```(?:json)?\s*", "", text).strip().rstrip("`").strip()
        # Find the outermost JSON object
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            raise ValueError(f"No JSON object found in LLM response:\n{text[:500]}")
        return output_model.model_validate_json(match.group())

    def simple_call(
        self,
        messages: list[dict],
        system: str = "",
        max_tokens: int = 4096,
    ) -> str:
        """Plain text call — used for Phase 1 research summaries."""
        response = self.client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
        )
        for block in response.content:
            if getattr(block, "type", None) == "text":
                return block.text
        return ""
