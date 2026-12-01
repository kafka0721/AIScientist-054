"""Pydantic v2 请求与响应模型。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6, max_length=128)
    full_name: str = Field(min_length=1, max_length=80)
    role: str = Field(default="researcher", max_length=32)
    team_id: int | None = None
    new_team_name: str = Field(default="", max_length=120)
    new_team_code: str = Field(default="", max_length=64)


class JoinTeamRequest(BaseModel):
    invite_code: str = Field(min_length=2, max_length=32)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    full_name: str
    role: str
    role_label: str = ""
    team_id: int | None = None
    team_name: str = ""
    team_invite_code: str = ""
    is_active: bool = True


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class TeamCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=1, max_length=64)
    description: str = ""
    leader_name: str = ""


class TeamUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None
    leader_name: str | None = None
    status: str | None = None
    version: int | None = None


class AuthorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    orcid: str | None = None
    affiliation: str = ""
    email: str = ""
    research_areas: str = ""


class AuthorUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    orcid: str | None = None
    affiliation: str | None = None
    email: str | None = None
    research_areas: str | None = None
    status: str | None = None
    version: int | None = None


class TopicCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=1, max_length=64)
    parent_id: int | None = None
    keywords: list[str] = Field(default_factory=list)
    description: str = ""


class TopicUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    parent_id: int | None = None
    keywords: list[str] | None = None
    description: str | None = None
    status: str | None = None
    version: int | None = None


class LiteratureCreate(BaseModel):
    title: str = Field(min_length=2, max_length=500)
    doi: str | None = None
    abstract: str = ""
    full_text: str = ""
    year: int = Field(default=2025, ge=1950, le=2035)
    venue: str = ""
    author_names: list[str] = Field(default_factory=list)
    author_ids: list[int] = Field(default_factory=list)
    topic_ids: list[int] = Field(default_factory=list)
    methods: list[str] = Field(default_factory=list)
    datasets: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    tag_due_days: int | None = None


class LiteratureUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=500)
    doi: str | None = None
    abstract: str | None = None
    full_text: str | None = None
    year: int | None = Field(default=None, ge=1950, le=2035)
    venue: str | None = None
    author_ids: list[int] | None = None
    topic_ids: list[int] | None = None
    methods: list[str] | None = None
    datasets: list[str] | None = None
    keywords: list[str] | None = None
    status: str | None = None
    comment: str = ""
    version: int | None = None


class LiteratureTaggingRequest(BaseModel):
    topic_ids: list[int] = Field(default_factory=list)
    methods: list[str] = Field(default_factory=list)
    datasets: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    comment: str = ""
    version: int | None = None


class WorkflowActionRequest(BaseModel):
    action: str = Field(pattern="^(submit|approve|reject|withdraw|reopen)$")
    comment: str = ""
    version: int | None = None


class NoteWorkflowActionRequest(BaseModel):
    action: str = Field(pattern="^(submit|approve|reject|withdraw|reopen|request_edit|approve_edit|reject_edit)$")
    comment: str = ""
    version: int | None = None


class BatchLiteratureImportRequest(BaseModel):
    items: list[LiteratureCreate] = Field(min_length=1, max_length=2000)
    auto_tag: bool = True
    async_index: bool = True


class CitationCreate(BaseModel):
    citing_literature_id: int
    cited_literature_id: int
    relation_type: str = Field(default="builds_on", pattern="^(builds_on|compares|extends|contradicts|survey)$")
    context_snippet: str = Field(min_length=4, max_length=2000)
    page_number: int = Field(default=1, ge=1, le=2000)
    source_type: str = "manual"


class CitationUpdate(BaseModel):
    relation_type: str | None = Field(default=None, pattern="^(builds_on|compares|extends|contradicts|survey)$")
    context_snippet: str | None = Field(default=None, min_length=4, max_length=2000)
    page_number: int | None = Field(default=None, ge=1, le=2000)
    workflow_status: str | None = None
    status: str | None = None
    comment: str = ""
    version: int | None = None


class EvidenceAnchor(BaseModel):
    literature_id: int
    title: str
    year: int | None = None
    doi: str | None = None
    page: int = 1
    quote: str = ""


class NoteCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1)
    literature_id: int | None = None
    note_type: str = Field(default="reading_note", pattern="^(reading_note|review_clue|method_comparison|ai_synthesis)$")
    evidence_anchors: list[EvidenceAnchor] = Field(default_factory=list)


class NoteUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    content: str | None = None
    literature_id: int | None = None
    note_type: str | None = None
    evidence_anchors: list[EvidenceAnchor] | None = None
    status: str | None = None
    comment: str = ""
    version: int | None = None


class SearchQuery(BaseModel):
    q: str = ""
    match_mode: str = Field(default="smart", pattern="^(smart|all|any)$")
    topic_id: int | None = None
    author: str = ""
    method: str = ""
    dataset: str = ""
    year_from: int | None = None
    year_to: int | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class BatchSearchRequest(BaseModel):
    queries: list[str] = Field(min_length=1, max_length=50)
    limit_per_query: int = Field(default=10, ge=1, le=50)


class SavedSearchCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    query_text: str = Field(default="", max_length=500)
    match_mode: str = Field(default="smart", pattern="^(smart|all|any)$")
    filters_json: dict[str, Any] = Field(default_factory=dict)
    comment: str = ""


class SavedSearchUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    query_text: str | None = Field(default=None, max_length=500)
    match_mode: str | None = Field(default=None, pattern="^(smart|all|any)$")
    filters_json: dict[str, Any] | None = None
    comment: str = ""
    version: int | None = None


class VersionCommentRequest(BaseModel):
    comment: str = ""
    version: int | None = None


class SynthesisRequest(BaseModel):
    topic_id: int | None = None
    query: str = ""
    literature_ids: list[int] = Field(default_factory=list)
    use_aiscientist: bool = False
    save_as_team_note: bool = False
    note_title: str = ""


class MasterBatchImportRequest(BaseModel):
    items: list[dict[str, Any]] = Field(min_length=1, max_length=500)


class PageMeta(BaseModel):
    total: int
    page: int
    page_size: int
    pages: int


class TransitionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    entity_type: str
    entity_id: int
    from_status: str
    to_status: str
    action: str
    operator_name: str
    comment: str
    created_at: datetime
