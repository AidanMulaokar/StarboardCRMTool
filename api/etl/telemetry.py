from __future__ import annotations
import threading
import time
from dataclasses import dataclass, field
from typing import Any

MODEL_PRICING: dict[str, dict[str, float]] = {
    "gpt-4.1":      {"input": 2.00 / 1_000_000, "output": 8.00 / 1_000_000},
    "gpt-4.1-mini": {"input": 0.40 / 1_000_000, "output": 1.60 / 1_000_000},
}


@dataclass
class _ModelStats:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    input_chars: int = 0
    cost_usd: float = 0.0
    total_latency_s: float = 0.0

    @property
    def avg_latency_s(self) -> float:
        return self.total_latency_s / self.calls if self.calls else 0.0


class TelemetryTracker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._models: dict[str, _ModelStats] = {}
        self._wall_start = time.monotonic()

    def record(self, model: str, usage: Any, latency_s: float, input_chars: int = 0) -> None:
        pricing = MODEL_PRICING.get(model, {"input": 0.0, "output": 0.0})
        input_tok = getattr(usage, "prompt_tokens", 0) or 0
        output_tok = getattr(usage, "completion_tokens", 0) or 0
        cost = input_tok * pricing["input"] + output_tok * pricing["output"]

        with self._lock:
            if model not in self._models:
                self._models[model] = _ModelStats()
            s = self._models[model]
            s.calls += 1
            s.input_tokens += input_tok
            s.output_tokens += output_tok
            s.input_chars += input_chars
            s.cost_usd += cost
            s.total_latency_s += latency_s

    def summary(self) -> dict:
        with self._lock:
            models_out = {}
            total_calls = 0
            total_input_tok = 0
            total_output_tok = 0
            total_input_chars = 0
            total_cost = 0.0
            total_latency = 0.0

            for model, s in self._models.items():
                models_out[model] = {
                    "calls": s.calls,
                    "input_tokens": s.input_tokens,
                    "output_tokens": s.output_tokens,
                    "input_chars": s.input_chars,
                    "cost_usd": round(s.cost_usd, 4),
                    "avg_latency_s": round(s.avg_latency_s, 3),
                    "total_latency_s": round(s.total_latency_s, 2),
                }
                total_calls += s.calls
                total_input_tok += s.input_tokens
                total_output_tok += s.output_tokens
                total_input_chars += s.input_chars
                total_cost += s.cost_usd
                total_latency += s.total_latency_s

            wall_elapsed = time.monotonic() - self._wall_start
            return {
                "models": models_out,
                "total": {
                    "calls": total_calls,
                    "input_tokens": total_input_tok,
                    "output_tokens": total_output_tok,
                    "input_chars": total_input_chars,
                    "cost_usd": round(total_cost, 4),
                    "total_llm_latency_s": round(total_latency, 2),
                    "wall_elapsed_s": round(wall_elapsed, 2),
                },
            }

    def print_summary(self, label: str = "") -> None:
        s = self.summary()
        header = f"=== Telemetry{': ' + label if label else ''} ==="
        print(f"\n{header}")
        print(f"{'Model':<18} {'Calls':>6} {'Input Tok':>12} {'Output Tok':>12} {'Cost USD':>10} {'Avg Lat':>9}")
        print("-" * 72)
        for model, m in s["models"].items():
            print(
                f"{model:<18} {m['calls']:>6} {m['input_tokens']:>12,} {m['output_tokens']:>12,} "
                f"${m['cost_usd']:>9.4f} {m['avg_latency_s']:>8.2f}s"
            )
        t = s["total"]
        print("-" * 72)
        wall = t["wall_elapsed_s"]
        wall_str = f"{int(wall // 60)}m {int(wall % 60)}s"
        print(f"{'TOTAL':<18} {t['calls']:>6} {'':>12} {'':>12} ${t['cost_usd']:>9.4f}  wall: {wall_str}")
        print()
