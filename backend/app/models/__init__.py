"""SQLAlchemy ORM models.

All model classes are imported here so that ``import app.models`` registers every
table on ``Base.metadata``. Alembic's env.py and the migration runner rely on this
for autogenerate comparison and legacy schema adoption.
"""

from app.models.access_token import AccessToken
from app.models.account_deletion import AccountDeletionReceipt, DeletionWork
from app.models.agent import (
    AgentApproval,
    AgentArtifact,
    AgentMessage,
    AgentRuntimeSlot,
    AgentSession,
    AgentToolLedger,
    AgentToolResult,
)
from app.models.assessment import AssessmentResult, UserConstraint
from app.models.audit import AuditEvent
from app.models.career_documents import CareerDocumentVersion, CareerDossier
from app.models.career_report import CareerReport
from app.models.chat_archive import ChatArchiveSession
from app.models.conversation import ConversationMessage, ConversationThread
from app.models.evaluation import EvaluationRun
from app.models.evidence import Evidence
from app.models.heartbeat import RuntimeHeartbeat
from app.models.index_generation import IndexGeneration
from app.models.intelligence_job import (
    IntelligenceAttempt,
    IntelligenceCoverage,
    IntelligenceJob,
    IntelligenceUnit,
)
from app.models.job_analysis import JobAnalysis
from app.models.learning import LearningProgress, SavedJob
from app.models.mcp_connector import AgentMcpConnector
from app.models.multi import AgentTask, AgentTaskBudgetUse, AgentTeamMessage
from app.models.notification import AgentNotificationRead
from app.models.owner_migration import OwnerMigrationState
from app.models.parsed_block import ParsedBlock
from app.models.personal_calendar import PersonalCalendarRule
from app.models.personal_dependency import PersonalDependency
from app.models.personal_finding import (
    FindingCitation,
    FindingDecision,
    FindingEffect,
    PersonalFinding,
    PersonalFindingVersion,
    PersonalTopic,
    TopicMembership,
)
from app.models.personal_interview import PersonalInterview
from app.models.personal_profile import (
    PersonalClaim,
    PersonalClaimVersion,
    PersonalImportBatch,
    PersonalImportMessage,
    PersonalImportMessageSource,
)
from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.models.personal_sample import PersonalSampleWorkspace
from app.models.personal_week import PersonalWeek, PersonalWeekLog, PersonalWeekVersion
from app.models.profile import ProfileBuildState, ProfileItem
from app.models.profile_extension import DimensionDefinition, ProfileExtension
from app.models.profile_suppression import ProfileSuppression
from app.models.profile_update import ProfileUpdateProposal
from app.models.role import AgentRole
from app.models.run import AgentRun, EvidenceIndexWork, RunEvent, RunScope, RunStep
from app.models.runtime_epoch import RuntimeEpoch
from app.models.schedule import AgentSchedule, AgentScheduleOccurrence
from app.models.source_document import SourceDocument
from app.models.wake import AgentWakeReport
from app.models.wiki import WikiPage, WikiRevision

__all__ = [
    "AccessToken",
    "AgentApproval",
    "AgentArtifact",
    "AgentMessage",
    "AgentToolLedger",
    "AgentToolResult",
    "AgentRun",
    "AgentRuntimeSlot",
    "AgentSession",
    "AccountDeletionReceipt",
    "DeletionWork",
    "AssessmentResult",
    "UserConstraint",
    "DimensionDefinition",
    "ProfileExtension",
    "AuditEvent",
    "CareerDossier",
    "CareerDocumentVersion",
    "CareerReport",
    "ChatArchiveSession",
    "ConversationThread",
    "ConversationMessage",
    "EvaluationRun",
    "Evidence",
    "EvidenceIndexWork",
    "IndexGeneration",
    "IntelligenceJob",
    "IntelligenceUnit",
    "IntelligenceAttempt",
    "IntelligenceCoverage",
    "JobAnalysis",
    "LearningProgress",
    "SavedJob",
    "AgentSchedule",
    "AgentScheduleOccurrence",
    "AgentTask",
    "AgentTaskBudgetUse",
    "AgentTeamMessage",
    "AgentMcpConnector",
    "AgentNotificationRead",
    "AgentRole",
    "AgentWakeReport",
    "OwnerMigrationState",
    "ParsedBlock",
    "PersonalDependency",
    "PersonalFinding",
    "PersonalFindingVersion",
    "FindingCitation",
    "FindingEffect",
    "FindingDecision",
    "PersonalTopic",
    "TopicMembership",
    "PersonalClaim",
    "PersonalClaimVersion",
    "PersonalImportBatch",
    "PersonalImportMessage",
    "PersonalImportMessageSource",
    "PersonalInterview",
    "PersonalRecord",
    "PersonalRecordVersion",
    "PersonalSampleWorkspace",
    "PersonalCalendarRule",
    "PersonalWeek",
    "PersonalWeekLog",
    "PersonalWeekVersion",
    "ProfileBuildState",
    "ProfileItem",
    "ProfileSuppression",
    "ProfileUpdateProposal",
    "RunEvent",
    "RunScope",
    "RunStep",
    "RuntimeEpoch",
    "RuntimeHeartbeat",
    "SourceDocument",
    "WikiPage",
    "WikiRevision",
]
