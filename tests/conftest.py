"""Make the repo root importable so `import config` / `import dp_engine` work
regardless of where pytest is invoked from. Also force offline LLM mode so tests
are deterministic and never hit the network."""

from __future__ import annotations

import os
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

# Deterministic, offline: unset the key for the whole test session.
os.environ.pop("ANTHROPIC_API_KEY", None)
