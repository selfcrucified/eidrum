"""Opt-in native thinking for selected text turns, with a bounded fallback.

This is not a second model, a tool call, or a verification of correctness.
Only the provider's final answer enters chat history.
"""
from dataclasses import dataclass
import re
import time

from .model_routing import code_intent, is_vision
from .review import wants_review
from .routing import DEEP

DEPTH_BUDGETS = {"quick": 512, "standard": 1024, "deep": 2048}
DEPTH_MODES = ("auto", *DEPTH_BUDGETS)
AUTO_BUDGET = DEPTH_BUDGETS["standard"]
MANUAL_BUDGET = DEPTH_BUDGETS["deep"]
COMPLEX_CODE = re.compile(r"\b(?:отладь|исправь|проверь|отрефактори|оптимизируй|debug|fix|review|refactor|optimize)\b", re.I)
# Strong/short deliberation requests concern the *thinking effort*, not the
# length of the visible answer. "Только число" alone never reduces reasoning.
QUICK_THINK = re.compile(r"\b(?:подумай (?:быстро|недолго)|быстро прикинь|быстро проверь|think briefly|quickly reason|quickly review)\b", re.I)
STRONG_THINK = re.compile(
    r"\b(?:подумай глубже|очень тщательно|максимально тщательно|глубокий анализ|"
    r"разбери пошагово|проанализируй пошагово|проверь все варианты|"
    r"think deeply|reason step by step|analyze in depth|consider all alternatives)\b", re.I)



@dataclass(frozen=True)
class ThinkingChoice:
    mode: str
    enabled: bool = False
    reason: str = "off"
    budget: int = 0
    depth: str = "none"
    depth_reason: str = ""

    def metadata(self):
        return {"mode": self.mode, "enabled": self.enabled, "reason": self.reason,
                "budget": self.budget, "depth": self.depth, "depth_reason": self.depth_reason,
                "attempts": 0, "status": "pending" if self.enabled else "skipped"}


def select_depth(mode, prompt, requested="auto"):
    """Cheap, conservative per-turn heuristic; not a measured capability score.

    Only the instruction prefix (before pasted fenced source) can set the
    automatic depth. Explicit UI choice has priority. Do not equate brevity
    of the answer or a long prompt on its own with reasoning complexity.
    """
    if requested not in DEPTH_MODES:
        raise ValueError("Некорректная глубина мышления")
    if requested != "auto":
        return requested, "explicit_depth"
    if mode == "on":
        return "deep", "manual_default"
    instruction = prompt.strip().split("```", 1)[0][:600]
    if STRONG_THINK.search(instruction) or (code_intent(instruction) and len(prompt) > 1600):
        return "deep", "complex_instruction"
    if QUICK_THINK.search(instruction):
        return "quick", "explicit_brief_thinking"
    return "standard", "standard_default"


def choose_thinking(mode, route, prompt, model, provider, *, route_mode="auto",
                    review_mode="auto", images=False, attachments=False, depth="auto"):
    """Only ask for model capability metadata on an eligible turn.

    Existing explicit self-review wins over native thinking. In auto mode,
    a successful native pass replaces the *implicit* complex-task review,
    rather than chaining both expensive workflows. Manual chat has no
    automatic escalation; the user can explicitly select native thinking.
    """
    if mode == "off":
        return ThinkingChoice(mode)
    if route.kind not in {"chat", "review", "memory", "fast"}:
        return ThinkingChoice(mode, reason="special_route")
    if images or is_vision(model) or attachments:
        return ThinkingChoice(mode, reason="attachment_or_vision")
    if review_mode == "on" or (route.review and wants_review(review_mode, prompt)):
        return ThinkingChoice(mode, reason="explicit_review")
    if mode == "auto":
        if route_mode != "auto" or route.kind not in {"chat", "review"}:
            return ThinkingChoice(mode, reason="ordinary_turn")
        instruction = prompt.strip().split("```", 1)[0][:600]
        if not (route.reason in {"standalone_fact", "correction_request"} or DEEP.search(prompt) or QUICK_THINK.search(instruction) or STRONG_THINK.search(instruction)
                or (code_intent(prompt) and COMPLEX_CODE.search(prompt[:600]))):
            return ThinkingChoice(mode, reason="ordinary_turn")
    # Capability metadata is authoritative for the local installed model,
    # never infer thinking support from its name or pretend unknown is yes.
    try:
        support = provider.supports_thinking(model)
    except Exception:
        support = None
    if support is not True:
        return ThinkingChoice(mode, reason="unsupported" if support is False else "capability_unknown")
    selected, reason = select_depth(mode, prompt, depth)
    return ThinkingChoice(mode, True, "manual" if mode == "on" else
                          "factual_turn" if route.reason == "standalone_fact" else
                          "correction_turn" if route.reason == "correction_request" else "complex_turn",
                          DEPTH_BUDGETS[selected], selected, reason)


def thinking_stream(provider, model, messages, choice, metadata, stage, *, fallback_stream=None):
    """Stream final content only; at most one ordinary retry if no answer began.

    Never retry after visible content or on generator cancellation. A budget
    cutoff with partial content stays visibly incomplete, not a successful
    answer. Thinking text itself is discarded, including on failure.
    """
    visible = False
    observed = False
    final = False
    stage("starting")
    last_progress = time.monotonic()
    stream = None
    try:
        metadata["attempts"] = 1
        stream = provider.stream_thinking(model, messages, choice.budget)
        for chunk in stream:
            msg = chunk.get("message", {})
            if msg.get("tool_calls"):
                raise RuntimeError("Unexpected tool call in native thinking")
            if msg.get("thinking"):
                # Periodic status flush lets a disconnected browser stop a long
                # native pass without sending the model's hidden text.
                now = time.monotonic()
                if not observed or now - last_progress >= 3:
                    observed = True
                    metadata["observed"] = True
                    stage("thinking")
                    last_progress = now
            content = msg.get("content", "")
            if not isinstance(content, str):
                raise ValueError("Invalid content in native thinking")
            if content and content.strip() and not visible:
                visible = True
                stage("answer")
            # Whitespace alone must not count as a visible answer or leak
            # before a fallback. Only native separate reasoning is discarded.
            if chunk.get("done"):
                final = True
                if not visible:
                    metadata["fallback_reason"] = "budget_without_answer" if chunk.get("done_reason") == "length" else "empty_answer"
                    break
                metadata["status"] = "truncated" if chunk.get("done_reason") == "length" else "completed"
                metadata["observed"] = observed
            if (visible and content) or (final and visible):
                yield {**chunk, "message": {"content": content}}
            if final:
                if visible:
                    return
                break
        if not final:
            raise RuntimeError("Native thinking stream ended without completion")
    except (GeneratorExit, BrokenPipeError, ConnectionResetError):
        if metadata["status"] == "pending":
            metadata.update(status="interrupted", observed=observed)
        raise
    except Exception:
        if visible:
            metadata.update(status="interrupted", observed=observed)
            raise
        metadata["fallback_reason"] = "provider_error"
    finally:
        if stream is not None:
            stream.close()
    # No user-visible answer was emitted, so no duplicate text on retry.
    metadata.update(status="fallback", observed=observed)
    stage("fallback")
    metadata["attempts"] = 2
    fallback = None
    fallback_visible = False
    fallback_finished = False
    try:
        fallback = (fallback_stream or provider.stream)(model, messages)
        for chunk in fallback:
            msg = chunk.get("message", {})
            content = msg.get("content", "")
            if msg.get("tool_calls"):
                raise RuntimeError("Unexpected tool call in ordinary fallback")
            fallback_visible = fallback_visible or bool(content.strip())
            if chunk.get("done"):
                if not fallback_visible:
                    raise RuntimeError("Обычный ответ после мышления пуст")
                if chunk.get("done_reason") == "length":
                    metadata["status"] = "fallback_truncated"
                fallback_finished = True
                yield {**chunk, "message":{"content":content}}
                return
            if content:
                yield {**chunk, "message":{"content":content}}
        raise RuntimeError("Обычный ответ после мышления не завершён")
    except (GeneratorExit, BrokenPipeError, ConnectionResetError):
        if not fallback_finished:
            metadata["status"] = "interrupted"
        raise
    except Exception:
        metadata["status"] = "fallback_failed"
        raise
    finally:
        if fallback is not None:
            fallback.close()
