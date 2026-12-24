"""Distribute the two public T2 market examples included in this package."""

from datetime import datetime, timezone
from pathlib import Path

import yaml
from fastapi import APIRouter

from fba_bench_api.models.template import Template, TemplateResponse

router = APIRouter(prefix="/templates", tags=["templates"])
EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
NAMES = ("t2-fixed.yaml", "t2-seller.yaml")


def example_templates() -> TemplateResponse:
    """Use bundled examples consistently in a checkout and in an installed wheel."""
    examples: list[Template] = []
    for name in NAMES:
        source = EXAMPLES / name
        content = source.read_text(encoding="utf-8")
        modified = datetime.fromtimestamp(source.stat().st_mtime, tz=timezone.utc)
        examples.append(
            Template(
                name=name,
                path=f"examples/{name}",
                content=content,
                parsed=yaml.safe_load(content),
                size=len(content.encode("utf-8")),
                modified=modified.isoformat(),
            )
        )
    return TemplateResponse(templates=examples)


@router.get("/", response_model=TemplateResponse)
@router.get("", response_model=TemplateResponse, include_in_schema=False)
async def get_templates() -> TemplateResponse:
    """Return matched T2 examples for fixed and seller-relative customer budgets."""
    return example_templates()
