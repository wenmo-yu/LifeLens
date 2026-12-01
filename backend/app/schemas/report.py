from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field


class ReportDraftInput(BaseModel):
    job_analysis_id: str = Field(min_length=1, max_length=36)
    assessment_result_ids: list[Annotated[str, Field(min_length=1, max_length=36)]] = Field(
        default_factory=list, max_length=3,
    )


class CareerReportGenerateRequest(ReportDraftInput):
    user_id: str = Field(min_length=1, max_length=128)


class CareerReportEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_plan: list[Annotated[str, Field(min_length=1, max_length=1000)]] = Field(max_length=12)
    note: str = Field(default="", max_length=2000)


class CareerReportRead(BaseModel):
    id: str
    user_id: str
    job_analysis_id: str
    version: int
    title: str
    content: dict[str, Any]
    markdown: str
    model_diagnostics: dict[str, Any]
    is_stale: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
