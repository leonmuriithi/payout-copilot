from dataclasses import dataclass, field
from decimal import Decimal

from .guardrails import SYSTEM_PROMPT, Limits
from .pricing import cost_usd


@dataclass
class ToolCallRecord:
    name: str
    args: dict
    ok: bool
    truncated: bool


@dataclass
class CopilotResult:
    answer: str
    tool_calls: list = field(default_factory=list)
    iterations: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal = Decimal("0")
    truncated: bool = False
    stop_reason: str = ""


class Copilot:
    """Runs the tool-use loop: ask the model, execute the tools it requests, repeat.

    Guardrails: iteration cap, per-question token budget, validated tool arguments,
    read-only tools, truncated tool output, and an audit callback for every tool call.
    """

    def __init__(self, llm, registry, pricing, limits=None, system_prompt=SYSTEM_PROMPT,
                 on_tool_call=None):
        self.llm = llm
        self.registry = registry
        self.pricing = pricing
        self.limits = limits or Limits()
        self.system_prompt = system_prompt
        self.on_tool_call = on_tool_call

    def ask(self, question):
        if not isinstance(question, str) or not question.strip():
            raise ValueError("question must be a non-empty string")
        if len(question) > 2000:
            raise ValueError("question is too long")

        messages = [{"role": "user", "content": question.strip()}]
        result = CopilotResult(answer="")
        text_so_far = []

        for iteration in range(1, self.limits.max_iterations + 1):
            response = self.llm.create(
                system=self.system_prompt, messages=messages,
                tools=self.registry.anthropic_specs(),
                max_tokens=self.limits.max_tokens_per_call,
            )
            result.iterations = iteration
            result.input_tokens += response.input_tokens
            result.output_tokens += response.output_tokens
            result.stop_reason = response.stop_reason
            messages.append({"role": "assistant", "content": response.blocks})

            text = "".join(b["text"] for b in response.blocks if b["type"] == "text").strip()
            if text:
                text_so_far.append(text)

            tool_uses = [b for b in response.blocks if b["type"] == "tool_use"]
            if response.stop_reason != "tool_use" or not tool_uses:
                result.answer = text or "I could not produce an answer."
                result.truncated = response.stop_reason == "max_tokens"
                return self._finish(result)

            tool_results = []
            for block in tool_uses:
                outcome = self.registry.execute(block["name"], block["input"])
                record = ToolCallRecord(block["name"], block["input"], outcome.ok, outcome.truncated)
                result.tool_calls.append(record)
                if self.on_tool_call:
                    self.on_tool_call(record)
                tool_results.append({"type": "tool_result", "tool_use_id": block["id"],
                                     "content": outcome.content, "is_error": not outcome.ok})
            messages.append({"role": "user", "content": tool_results})

            if result.input_tokens + result.output_tokens >= self.limits.max_total_tokens:
                result.answer = self._partial(text_so_far, "token budget reached")
                result.truncated = True
                return self._finish(result)

        result.answer = self._partial(text_so_far, "step limit reached")
        result.truncated = True
        return self._finish(result)

    def _finish(self, result):
        result.cost_usd = cost_usd(self.pricing, result.input_tokens, result.output_tokens)
        return result

    @staticmethod
    def _partial(text_so_far, reason):
        prefix = " ".join(text_so_far).strip()
        note = f"I stopped before finishing ({reason}). Try a narrower question."
        return f"{prefix}\n\n{note}".strip()
