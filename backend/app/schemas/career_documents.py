from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, model_validator

Section = Literal[
    "education", "project", "work", "internship", "award", "research",
    "skill", "certificate", "volunteering",
]
SectionState = Literal["not_provided", "none", "provided"]
Kind = Literal["personal_bio", "interview_intro", "resume"]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)]
EvidenceID = Annotated[str, StringConstraints(min_length=1, max_length=36)]
Paragraph = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1600)]


class BasicInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ShortText = ""
    headline: ShortText = ""
    city: ShortText = ""
    email: ShortText = ""
    phone: ShortText = ""
    website: HttpUrl | None = None


class DossierEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    section: Section
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    organization: ShortText = ""
    role: ShortText = ""
    period: ShortText = ""
    status: ShortText = ""
    url: HttpUrl | None = None
    skills: list[ShortText] = Field(default_factory=list, max_length=24)
    bullets: list[Paragraph] = Field(default_factory=list, max_length=12)
    source_refs: list[EvidenceID] = Field(default_factory=list, max_length=12)


class DossierWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    basic_info: BasicInfo = Field(default_factory=BasicInfo)
    section_states: dict[Section, SectionState] = Field(default_factory=dict)
    entries: list[DossierEntry] = Field(default_factory=list, max_length=80)

    @model_validator(mode="after")
    def check_sections(self):
        if len({entry.id for entry in self.entries}) != len(self.entries):
            raise ValueError("Entry identifiers must be unique")
        provided = {entry.section for entry in self.entries}
        for section, state in self.section_states.items():
            if (state == "provided") != (section in provided):
                raise ValueError("Section state conflicts with its entries")
        return self


class DocumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Kind
    entry_ids: list[UUID] | None = Field(default=None, max_length=80)
    purpose: ShortText = ""
    language: Literal["zh-CN", "en"] = "zh-CN"
    max_chars: int = Field(default=500, ge=50, le=2400)
    analysis_id: UUID | None = None
    polish: bool = False


class DocumentSection(BaseModel):
    heading: ShortText = ""
    lines: list[Paragraph] = Field(default_factory=list, max_length=16)
    visible: bool = True


class DocumentContent(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    sections: list[DocumentSection] = Field(max_length=150)


class DocumentWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input: DocumentInput
    content: DocumentContent
    dossier_revision: int = Field(ge=0)
    deletion_epoch: int = Field(ge=0)
    document_id: UUID | None = None
    expected_version: int = Field(default=0, ge=0)
    save_key: UUID
