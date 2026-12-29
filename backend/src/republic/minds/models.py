"""The two words the rest of the engine needs to know about minds."""

from __future__ import annotations

from typing import Literal

# How a citizen decides: by the engine's scores and chances, or by asking a model.
Mind = Literal["rules", "model"]
# Who settled one particular decision: the rules, a model, an earlier answer of
# the model in the same situation, or the rules standing in for a model.
DecidedBy = Literal["rules", "model", "cache", "fallback"]
