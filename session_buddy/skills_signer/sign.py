"""Re-export of :mod:`mcp_common.skills_signer.sign`.

The signing API lives in ``mcp-common``. This module keeps the historical
``session_buddy.skills_signer.sign`` import path working.
"""

from __future__ import annotations

from mcp_common.skills_signer.sign import SignedPayload, SkillsSigner

__all__ = ["SignedPayload", "SkillsSigner"]
