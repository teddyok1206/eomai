"""Package-owned, reviewed exceptions to exact Notion curriculum matching."""

import json
from functools import lru_cache
from importlib.resources import files
from typing import Literal, Self

from pydantic import ConfigDict, Field, model_validator

from .curriculum import (
    INTEGRATED_SCIENCE_EDITORIAL_OUTLINE_SHA256,
    resolve_integrated_science_curriculum_scope,
)
from .models import FrozenModel, Sha256
from .validation import validate_contract


class NotionUnitReviewDecision(FrozenModel):
    model_config = ConfigDict(strict=True)

    row_number: int = Field(ge=2, le=200_000)
    external_number: str = Field(pattern=r"^[0-9]{5}$")
    administration_year: int = Field(ge=1900, le=2200)
    administration_month: int = Field(ge=1, le=12)
    item_number: int = Field(ge=1, le=200)
    observed_item_number: str = Field(min_length=1, max_length=32)
    observed_major_unit: str = Field(min_length=1, max_length=255)
    observed_middle_unit: str = Field(min_length=1, max_length=255)
    selected_unit_key: str = Field(pattern=r"^eom[.]is[.]middle[.][1-6]-[1-7]$")

    @property
    def exam_position(self) -> tuple[int, int, int]:
        return self.administration_year, self.administration_month, self.item_number

    @model_validator(mode="after")
    def preserve_valid_observed_number(self) -> Self:
        observed = self.observed_item_number
        if observed.isascii() and observed.isdigit() and int(observed) != self.item_number:
            raise ValueError("a reviewed unit must preserve a valid printed number")
        return self


class PastExamNotionUnitReview(FrozenModel):
    schema_version: Literal["past-exam-notion-unit-review/1.0"]
    workbook_sha256: Sha256
    mapping_sha256: Sha256
    outline_sha256: Sha256
    decisions: tuple[NotionUnitReviewDecision, ...] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def exact_review_scope(self) -> Self:
        if self.outline_sha256 != INTEGRATED_SCIENCE_EDITORIAL_OUTLINE_SHA256:
            raise ValueError("reviewed unit decisions target another curriculum outline")
        if (
            len({row.row_number for row in self.decisions}) != len(self.decisions)
            or len({row.external_number for row in self.decisions}) != len(self.decisions)
            or len({row.exam_position for row in self.decisions}) != len(self.decisions)
        ):
            raise ValueError("reviewed unit decisions contain a duplicate identity")
        for row in self.decisions:
            resolve_integrated_science_curriculum_scope(row.selected_unit_key)
        return self


@lru_cache(maxsize=1)
def load_past_exam_notion_unit_review() -> PastExamNotionUnitReview:
    resource = files("eom_catalog_contracts").joinpath(
        "resources", "curriculum", "past-exam-notion-unit-review-2026-11-25.json"
    )
    body = json.loads(resource.read_bytes())
    validate_contract("past-exam-notion-unit-review", body)
    return PastExamNotionUnitReview.model_validate(body)
