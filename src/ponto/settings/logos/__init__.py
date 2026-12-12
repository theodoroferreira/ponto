"""Provider logos, from @lobehub/icons-static-svg (MIT, see LICENSE).

The marks belong to their companies; here they only identify each provider.
"""

from __future__ import annotations

from pathlib import Path


def logo_svg(provider_id: str, color: str) -> bytes:
    """SVG of a provider; `color` paints single-color logos (ChatGPT) to fit the theme."""
    svg = (Path(__file__).parent / f"{provider_id}.svg").read_text(encoding="utf-8")
    return svg.replace("currentColor", color).encode("utf-8")
