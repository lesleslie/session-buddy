"""Re-export of :mod:`mcp_common.skills_signer.verify`.

The verification trust boundary lives in ``mcp-common``. This module
keeps the historical ``session_buddy.skills_signer.verify`` import path
working.
"""

from __future__ import annotations

from mcp_common.skills_signer.verify import verify_signature

__all__ = ["verify_signature"]
