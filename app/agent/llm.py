from dataclasses import dataclass
from typing import Any, Protocol


class LLMError(Exception):
    pass


@dataclass
class LLMResponse:
    blocks: list            # [{"type": "text", ...} | {"type": "tool_use", "id", "name", "input"}]
    stop_reason: str        # "tool_use", "end_turn", "max_tokens", ...
    input_tokens: int
    output_tokens: int


class LLMClient(Protocol):
    def create(self, *, system: str, messages: list, tools: list, max_tokens: int) -> LLMResponse:
        ...


class AnthropicClient:
    """Thin adapter around the Anthropic Messages API.

    Keeping the SDK behind LLMClient means the agent loop is tested with a scripted fake
    and the SDK can be swapped or upgraded in one place.
    """

    def __init__(self, model, api_key=None, client=None, timeout=30.0):
        self.model = model
        if client is None:
            import anthropic  # imported lazily so tests do not need the SDK
            client = anthropic.Anthropic(api_key=api_key, timeout=timeout)
        self._client = client

    def create(self, *, system, messages, tools, max_tokens):
        try:
            resp = self._client.messages.create(
                model=self.model, max_tokens=max_tokens, system=system,
                messages=messages, tools=tools,
            )
        except Exception as exc:  # noqa: BLE001
            raise LLMError(f"{type(exc).__name__}: {exc}") from exc

        blocks: list[Any] = []
        for block in resp.content:
            if block.type == "text":
                blocks.append({"type": "text", "text": block.text})
            elif block.type == "tool_use":
                blocks.append({"type": "tool_use", "id": block.id,
                               "name": block.name, "input": dict(block.input)})
        return LLMResponse(blocks=blocks, stop_reason=resp.stop_reason,
                           input_tokens=resp.usage.input_tokens,
                           output_tokens=resp.usage.output_tokens)
