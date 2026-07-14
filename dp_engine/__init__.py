"""Deterministic Policy Engine — replayable AI operations gateway.

A staged control plane that decides whether a proposed production change is
``auto_approve``, ``human_review``, or ``block`` by combining deterministic
policy enforcement (pure code) with structured LLM risk reasoning, while
guaranteeing that AI advice can never bypass hard safety gates.
"""

__version__ = "1.0.0"
