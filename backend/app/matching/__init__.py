"""Deterministic, rules-based job/resume matching engine.

This package holds the pure, offline scorer used by the match reports. It never
touches the network, an LLM, or raw HTML: every value is derived from stored
structured fields so results are reproducible and explainable.
"""

from app.matching.rules import RuleScore, score_match

__all__ = ["RuleScore", "score_match"]
