"""FastAPI composition root: route adapters delegate to services."""

import logging
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from gevax import __version__
from gevax.config import Settings
from gevax.contracts import (
    AgentCreate,
    AgentOut,
    ApprovalCreate,
    ApprovalDecision,
    ApprovalOut,
    ExecutionOut,
    IntegrationCapabilityOut,
    IntegrationConnectionOut,
    IntegrationProviderOut,
    IntegrationStatusOut,
    IntegrationTestOut,
    KnowledgeDocumentCreate,
    KnowledgeDocumentOut,
    MessageCreate,
    MessageOut,
    SlackConnectRequest,
    TaskOut,
    TokenRequest,
    TokenResponse,
    ToolOut,
    ValidationIssue,
    VoiceSessionCreate,
    VoiceSessionOut,
    WorkflowCreate,
    WorkflowGenerationRequest,
    WorkflowGenerationResponse,
    WorkflowIntentAnalysis,
    WorkflowOut,
    WorkflowUpdate,
    WorkflowValidation,
    WorkflowVersionOut,
)
from gevax.db import get_session, make_engine, make_session_factory
from gevax.integration_framework import (
    DEFAULT_CREDENTIAL_RESOLVER,
    DEFAULT_REGISTRY,
    ExecutionContext,
    UnsupportedConnectorOperation,
)
from gevax.integrations import (
    IntegrationFailure,
    slack_fingerprint,
    valid_slack_webhook,
)
from gevax.models import (
    Agent,
    ApprovalRequest,
    AuditEvent,
    ConversationMessage,
    Execution,
    ExecutionStep,
    ToolIntegration,
    User,
    VoiceSession,
    Workflow,
    WorkflowVersion,
)
from gevax.security import Principal, current_principal, issue_token, require_admin, verify_password
from gevax.services import (
    TOOL_CATALOG,
    DomainError,
    add_message,
    audit,
    create_agent,
    create_voice_session,
    create_workflow,
    decide_approval,
    execute_workflow,
    ingest_document,
    list_tasks,
    request_approval,
    retrieve_knowledge,
    update_workflow,
    validate_workflow,
)
from gevax.voice_api import router as voice_router
from gevax.voice_engine import GeminiLiveGateway
from gevax.workflow_generation import GeminiWorkflowGenerator, WorkflowGenerationError

settings = Settings.from_env()
engine = make_engine(settings)
SessionLocal = make_session_factory(engine)
logging.basicConfig(
    level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)
logger = logging.getLogger("gevax.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.integration_registry.validate()
    yield
    app.state.engine.dispose()


app = FastAPI(
    title="GEVAX API",
    summary="Versioned API for voice-driven workflow automation",
    version=__version__,
    openapi_url="/openapi.json",
    docs_url="/docs",
    lifespan=lifespan,
)
app.state.settings = settings
app.state.engine = engine
app.state.SessionLocal = SessionLocal
app.state.integration_registry = DEFAULT_REGISTRY
app.state.voice_gateway_factory = lambda current_settings: GeminiLiveGateway(
    current_settings.gemini_api_key,
    current_settings.gemini_live_model,
    search_enabled=current_settings.gemini_search_enabled,
    tavily_api_key=current_settings.tavily_api_key,
    weather_enabled=current_settings.weather_enabled,
)
app.state.workflow_generator_factory = lambda current_settings: GeminiWorkflowGenerator(
    current_settings.gemini_api_key,
    current_settings.gemini_workflow_model,
    current_settings.gemini_workflow_fallback_model,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.allowed_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
)
STATIC_DIR = Path(__file__).parent / "static"
app.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")
app.include_router(voice_router)


@app.get("/", include_in_schema=False)
def voice_demo():
    return FileResponse(STATIC_DIR / "index.html")


@app.middleware("http")
async def request_logging(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))[:100]
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    logger.info(
        "request_complete method=%s path=%s status=%s request_id=%s",
        request.method,
        request.url.path,
        response.status_code,
        request_id,
    )
    return response


@app.exception_handler(DomainError)
async def domain_error_handler(_: Request, exc: DomainError):
    return JSONResponse(
        status_code=exc.status_code, content={"error": {"code": exc.code, "message": exc.message}}
    )


@app.exception_handler(RequestValidationError)
async def request_validation_error_handler(_: Request, exc: RequestValidationError):
    # Pydantic's default HTTP detail includes rejected input values. Omitting `input` and
    # `ctx` prevents credentials accidentally supplied in a rejected field from echoing back.
    return JSONResponse(
        status_code=422,
        content={
            "detail": [
                {"loc": error.get("loc", ()), "msg": error.get("msg", "Invalid request"), "type": error.get("type", "value_error")}
                for error in exc.errors()
            ]
        },
    )


@app.get("/healthz", tags=["system"])
def healthz():
    return {"status": "ok", "service": "gevax-api", "version": __version__}


@app.get("/readyz", tags=["system"])
def readyz(session: Session = Depends(get_session)):
    session.execute(text("SELECT 1"))
    return {"status": "ready", "database": "ok"}


@app.post("/v1/auth/dev-token", response_model=TokenResponse, tags=["auth"])
def dev_token(data: TokenRequest, request: Request, session: Session = Depends(get_session)):
    if request.app.state.settings.environment != "development":
        raise HTTPException(status_code=404, detail="Not found")
    user = session.scalar(select(User).where(User.email == data.email, User.active.is_(True)))
    if user is None or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return TokenResponse(
        access_token=issue_token(user, request.app.state.settings),
        expires_in=request.app.state.settings.token_ttl_seconds,
    )


@app.get("/v1/agents", response_model=list[AgentOut], tags=["agents"])
def agents(
    principal: Principal = Depends(current_principal), session: Session = Depends(get_session)
):
    rows = session.scalars(
        select(Agent).where(Agent.workspace_id == principal.workspace_id).order_by(Agent.created_at)
    )
    return [
        AgentOut(
            id=row.id,
            name=row.name,
            instructions=row.instructions,
            config=row.config_json,
            enabled=row.enabled,
        )
        for row in rows
    ]


@app.post("/v1/agents", response_model=AgentOut, status_code=201, tags=["agents"])
def create_agent_route(
    data: AgentCreate,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    row = create_agent(session, principal, data.name, data.instructions, data.config)
    return AgentOut(
        id=row.id,
        name=row.name,
        instructions=row.instructions,
        config=row.config_json,
        enabled=row.enabled,
    )


@app.post("/v1/voice-sessions", response_model=VoiceSessionOut, status_code=201, tags=["voice"])
def voice_session(
    data: VoiceSessionCreate,
    request: Request,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    row = create_voice_session(session, principal, data.locale)
    # Session storage is established, but Gemini Live transport is intentionally not claimed as connected.
    return VoiceSessionOut(
        id=row.id,
        status=row.status,
        provider="gemini_live",
        model=request.app.state.settings.gemini_live_model,
    )


@app.post("/v1/voice-sessions/{voice_session_id}/end", tags=["voice"])
def end_voice_session(
    voice_session_id: str,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    row = session.scalar(
        select(VoiceSession).where(
            VoiceSession.id == voice_session_id,
            VoiceSession.workspace_id == principal.workspace_id,
            VoiceSession.user_id == principal.user_id,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Voice session not found")
    if row.status != "ended":
        from datetime import datetime

        row.status = "ended"
        row.ended_at = datetime.now(UTC)
        session.commit()
    return {"schema_version": "v1", "id": row.id, "status": row.status}


@app.post("/v1/voice-sessions/{voice_session_id}/messages", status_code=201, tags=["voice"])
def persist_message(
    voice_session_id: str,
    data: MessageCreate,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    # Explicit transcript persistence endpoint; raw audio is never accepted or stored.
    row = add_message(session, principal, voice_session_id, data.role, data.text, data.metadata)
    return MessageOut(
        id=row.id, voice_session_id=row.voice_session_id, role=row.role, text=row.text
    )


@app.get(
    "/v1/voice-sessions/{voice_session_id}/messages",
    response_model=list[MessageOut],
    tags=["voice"],
)
def list_voice_messages(
    voice_session_id: str,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    voice = session.scalar(
        select(VoiceSession).where(
            VoiceSession.id == voice_session_id,
            VoiceSession.workspace_id == principal.workspace_id,
            VoiceSession.user_id == principal.user_id,
        )
    )
    if voice is None:
        raise HTTPException(status_code=404, detail="Voice session not found")
    rows = session.scalars(
        select(ConversationMessage)
        .where(
            ConversationMessage.voice_session_id == voice.id,
            ConversationMessage.workspace_id == principal.workspace_id,
        )
        .order_by(ConversationMessage.sequence)
    )
    return [
        MessageOut(id=row.id, voice_session_id=row.voice_session_id, role=row.role, text=row.text)
        for row in rows
    ]


@app.post(
    "/v1/knowledge/documents",
    response_model=KnowledgeDocumentOut,
    status_code=201,
    tags=["knowledge"],
)
def create_document(
    data: KnowledgeDocumentCreate,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    row = ingest_document(session, principal, data.title, data.content_text, data.source_uri)
    return KnowledgeDocumentOut(
        id=row.id, title=row.title, status=row.status, source_uri=row.source_uri
    )


@app.get("/v1/knowledge/search", response_model=list[KnowledgeDocumentOut], tags=["knowledge"])
def search_knowledge(
    q: str = Query(min_length=2, max_length=120),
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    rows = retrieve_knowledge(session, principal.workspace_id, q)
    return [
        KnowledgeDocumentOut(
            id=row.id, title=row.title, status=row.status, source_uri=row.source_uri
        )
        for row in rows
    ]


def workflow_output(row: Workflow) -> WorkflowOut:
    definition = row.definition_json
    return WorkflowOut(
        id=row.id,
        name=row.name,
        description=row.description,
        status=row.status,
        revision=row.revision,
        trigger=definition.get("trigger"),
        inputs=definition.get("inputs", []),
        conditions=definition.get("conditions", []),
        dependencies=definition.get("dependencies", []),
        expected_outputs=definition.get("expected_outputs", []),
        failure_handling=definition.get("failure_handling", ""),
        required_integrations=definition.get("required_integrations", []),
        execution_requirements=definition.get("execution_requirements", []),
        nodes=definition.get("nodes", []),
        connections=definition.get("connections", []),
    )


@app.post(
    "/v1/workflows/generate",
    response_model=WorkflowGenerationResponse,
    tags=["workflow-generation"],
)
def generate_workflow_route(
    data: WorkflowGenerationRequest,
    request: Request,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    turns = [turn.model_dump() for turn in data.turns]
    if data.voice_session_id is not None:
        voice = session.scalar(
            select(VoiceSession).where(
                VoiceSession.id == str(data.voice_session_id),
                VoiceSession.workspace_id == principal.workspace_id,
                VoiceSession.user_id == principal.user_id,
            )
        )
        if voice is None:
            raise HTTPException(status_code=404, detail="Voice session not found")
        voice_messages = session.scalars(
            select(ConversationMessage)
            .where(
                ConversationMessage.voice_session_id == voice.id,
                ConversationMessage.workspace_id == principal.workspace_id,
                ConversationMessage.role.in_(["user", "assistant"]),
            )
            .order_by(ConversationMessage.sequence)
            .limit(40)
        )
        turns = [
            {"role": message.role, "text": message.text[:12000]} for message in voice_messages
        ] + turns
    if data.source_text:
        turns.append({"role": "user", "text": data.source_text})
    turns = turns[-20:]
    if not turns:
        raise HTTPException(
            status_code=422,
            detail=(
                "No saved speech transcript in that voice session yet. "
                "Speak a complete turn, wait for the transcript, then try again."
            ),
        )

    existing = None
    workflow_row = None
    selected_agent_id = str(data.agent_id) if data.agent_id else None
    if data.workflow_id is not None:
        workflow_row = session.scalar(
            select(Workflow).where(
                Workflow.id == str(data.workflow_id),
                Workflow.workspace_id == principal.workspace_id,
            )
        )
        if workflow_row is None:
            raise HTTPException(status_code=404, detail="Workflow not found")
        if workflow_row.revision != data.expected_revision:
            raise HTTPException(status_code=409, detail="Workflow changed; reload before refining")
        if workflow_row.status not in {"draft", "denied"}:
            raise HTTPException(status_code=409, detail="Only draft workflows can be refined")
        existing = workflow_row.definition_json
        selected_agent_id = selected_agent_id or workflow_row.agent_id

    agent_instructions = ""
    if selected_agent_id:
        agent = session.scalar(
            select(Agent).where(
                Agent.id == selected_agent_id,
                Agent.workspace_id == principal.workspace_id,
                Agent.enabled.is_(True),
            )
        )
        if agent is None:
            raise HTTPException(status_code=404, detail="Enabled agent not found in this workspace")
        agent_instructions = agent.instructions

    search_text = " ".join(turn["text"] for turn in turns if turn["role"] == "user")
    search_terms = list(dict.fromkeys(word.strip(".,!?;:").lower() for word in search_text.split()))
    knowledge_rows = []
    seen_docs = set()
    for term in [word for word in search_terms if len(word) >= 4][:8]:
        for document in retrieve_knowledge(session, principal.workspace_id, term, limit=2):
            if document.id not in seen_docs:
                seen_docs.add(document.id)
                knowledge_rows.append(
                    {"title": document.title, "content": document.content_text[:4000]}
                )
            if len(knowledge_rows) >= 5:
                break
        if len(knowledge_rows) >= 5:
            break

    generator = request.app.state.workflow_generator_factory(request.app.state.settings)
    try:
        result = generator.generate(
            turns,
            agent_instructions=agent_instructions,
            knowledge=knowledge_rows,
            existing_workflow=existing,
        )
    except WorkflowGenerationError as exc:
        message = str(exc)
        status_code = 503 if "not configured" in message or "Install" in message else 502
        raise HTTPException(status_code=status_code, detail=message) from exc

    analysis = WorkflowIntentAnalysis(
        intent=result.intent,
        business_objective=result.business_objective,
        entities=result.entities,
        parameters=result.parameters,
        trigger=result.trigger,
        inputs=result.inputs,
        conditions=result.conditions,
        required_actions=result.required_actions,
        dependencies=result.dependencies,
        expected_outputs=result.expected_outputs,
        failure_handling=result.failure_handling,
        required_integrations=result.required_integrations,
        execution_requirements=result.execution_requirements,
        missing_information=result.missing_information,
        ambiguities=result.ambiguities,
        clarification_question=result.clarification_question,
    )
    if result.missing_information or result.ambiguities or result.workflow is None:
        question = result.clarification_question or (
            "What additional details should this workflow use? "
            + "; ".join((result.missing_information + result.ambiguities)[:4])
        )
        return WorkflowGenerationResponse(
            status="clarification_needed",
            analysis=analysis,
            clarification_question=question,
        )

    candidate = result.workflow
    if candidate.agent_id is None and selected_agent_id:
        candidate.agent_id = selected_agent_id
    definition = candidate.model_dump(mode="json", exclude={"schema_version"})
    order, issues = validate_workflow(definition)
    validation = WorkflowValidation(
        valid=not issues,
        issues=[ValidationIssue(**issue) for issue in issues],
        execution_order=order,
    )
    if issues:
        missing = list(result.missing_information)
        missing.extend(issue["message"] for issue in issues)
        question = result.clarification_question or (
            "This request needs an action or detail GEVAX cannot safely draft yet. "
            "Please clarify the supported action or integration you want."
        )
        analysis = analysis.model_copy(update={"missing_information": missing})
        return WorkflowGenerationResponse(
            status="clarification_needed",
            analysis=analysis,
            clarification_question=question,
            validation=validation,
        )

    if workflow_row is None:
        saved = create_workflow(session, principal, candidate)
    else:
        update_payload = candidate.model_dump(mode="python", exclude={"schema_version"})
        saved = update_workflow(
            session,
            principal,
            workflow_row.id,
            WorkflowUpdate(expected_revision=data.expected_revision, **update_payload),
        )
    return WorkflowGenerationResponse(
        status="ready",
        analysis=analysis,
        validation=validation,
        workflow=workflow_output(saved),
    )


@app.post("/v1/workflows", response_model=WorkflowOut, status_code=201, tags=["workflows"])
def create_workflow_route(
    data: WorkflowCreate,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    return workflow_output(create_workflow(session, principal, data))


@app.get("/v1/workflows", response_model=list[WorkflowOut], tags=["workflows"])
def workflows(
    principal: Principal = Depends(current_principal), session: Session = Depends(get_session)
):
    return [
        workflow_output(row)
        for row in session.scalars(
            select(Workflow)
            .where(Workflow.workspace_id == principal.workspace_id)
            .order_by(Workflow.updated_at.desc())
            .limit(100)
        )
    ]


@app.patch("/v1/workflows/{workflow_id}", response_model=WorkflowOut, tags=["workflows"])
def edit_workflow(
    workflow_id: str,
    data: WorkflowUpdate,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    return workflow_output(update_workflow(session, principal, workflow_id, data))


@app.get("/v1/workflows/{workflow_id}", response_model=WorkflowOut, tags=["workflows"])
def get_workflow(
    workflow_id: str,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    row = session.scalar(
        select(Workflow).where(
            Workflow.id == workflow_id, Workflow.workspace_id == principal.workspace_id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return workflow_output(row)


@app.get(
    "/v1/workflows/{workflow_id}/versions",
    response_model=list[WorkflowVersionOut],
    tags=["workflows"],
)
def workflow_versions(
    workflow_id: str,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    workflow = session.scalar(
        select(Workflow).where(
            Workflow.id == workflow_id,
            Workflow.workspace_id == principal.workspace_id,
        )
    )
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    rows = session.scalars(
        select(WorkflowVersion)
        .where(
            WorkflowVersion.workflow_id == workflow.id,
            WorkflowVersion.workspace_id == principal.workspace_id,
        )
        .order_by(WorkflowVersion.revision.desc())
    )
    return [
        WorkflowVersionOut(
            id=row.id,
            workflow_id=row.workflow_id,
            revision=row.revision,
            workflow_schema_version=row.schema_version,
            definition=row.definition_json,
            validation=row.validation_json or {},
            changes=row.changes_json or {},
            created_by=row.created_by,
            created_at=row.created_at,
        )
        for row in rows
    ]


@app.post("/v1/workflows/validate", response_model=WorkflowValidation, tags=["workflows"])
def validate_workflow_route(data: WorkflowCreate, _: Principal = Depends(current_principal)):
    order, issues = validate_workflow(data.model_dump(mode="json", exclude={"schema_version"}))
    return WorkflowValidation(
        valid=not issues,
        issues=[ValidationIssue(**issue) for issue in issues],
        execution_order=order,
    )


@app.post(
    "/v1/workflows/{workflow_id}/approvals",
    response_model=ApprovalOut,
    status_code=201,
    tags=["approvals"],
)
def approval_request(
    workflow_id: str,
    data: ApprovalCreate,
    request: Request,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    row = request_approval(
        session, principal, workflow_id, data.comment, request.app.state.settings
    )
    return ApprovalOut(
        id=row.id,
        workflow_id=row.workflow_id,
        workflow_version_id=row.workflow_version_id,
        requested_by=row.requested_by,
        status=row.status,
        comment=row.comment,
    )


@app.post("/v1/approvals/{approval_id}/decision", response_model=ApprovalOut, tags=["approvals"])
def approval_decision(
    approval_id: str,
    data: ApprovalDecision,
    request: Request,
    principal: Principal = Depends(require_admin),
    session: Session = Depends(get_session),
):
    row = decide_approval(
        session,
        principal,
        approval_id,
        data.decision,
        data.comment,
        allow_requester_approval=(
            request.app.state.settings.environment == "development"
            and request.app.state.settings.single_user_mode
        ),
    )
    return ApprovalOut(
        id=row.id,
        workflow_id=row.workflow_id,
        workflow_version_id=row.workflow_version_id,
        requested_by=row.requested_by,
        status=row.status,
        comment=row.comment,
    )


@app.get("/v1/approvals", response_model=list[ApprovalOut], tags=["approvals"])
def list_approvals(
    principal: Principal = Depends(require_admin), session: Session = Depends(get_session)
):
    rows = session.scalars(
        select(ApprovalRequest)
        .where(ApprovalRequest.workspace_id == principal.workspace_id)
        .order_by(ApprovalRequest.created_at.desc())
        .limit(100)
    )
    return [
        ApprovalOut(
            id=row.id,
            workflow_id=row.workflow_id,
            workflow_version_id=row.workflow_version_id,
            requested_by=row.requested_by,
            status=row.status,
            comment=row.comment,
        )
        for row in rows
    ]


@app.post(
    "/v1/workflows/{workflow_id}/executions",
    response_model=ExecutionOut,
    status_code=201,
    tags=["executions"],
)
def run_workflow(
    workflow_id: str,
    approval_id: str,
    request: Request,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    row = execute_workflow(session, principal, workflow_id, approval_id, request.app.state.settings)
    steps = list(
        session.scalars(
            select(ExecutionStep)
            .where(
                ExecutionStep.execution_id == row.id,
                ExecutionStep.workspace_id == principal.workspace_id,
            )
            .order_by(ExecutionStep.sequence)
        )
    )
    return ExecutionOut(
        id=row.id,
        workflow_id=row.workflow_id,
        workflow_version_id=row.workflow_version_id,
        approval_id=row.approval_id,
        status=row.status,
        started_at=row.started_at,
        finished_at=row.finished_at,
        error_summary=row.error_summary,
        steps=[
            {
                "id": s.id,
                "node_key": s.node_key,
                "sequence": s.sequence,
                "status": s.status,
                "started_at": s.started_at,
                "finished_at": s.finished_at,
                "output": s.output_json,
                "error": s.error_text,
            }
            for s in steps
        ],
    )


@app.get("/v1/executions/{execution_id}", response_model=ExecutionOut, tags=["executions"])
def get_execution(
    execution_id: str,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    row = session.scalar(
        select(Execution).where(
            Execution.id == execution_id, Execution.workspace_id == principal.workspace_id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Execution not found")
    steps = list(
        session.scalars(
            select(ExecutionStep)
            .where(
                ExecutionStep.execution_id == row.id,
                ExecutionStep.workspace_id == principal.workspace_id,
            )
            .order_by(ExecutionStep.sequence)
        )
    )
    return ExecutionOut(
        id=row.id,
        workflow_id=row.workflow_id,
        workflow_version_id=row.workflow_version_id,
        approval_id=row.approval_id,
        status=row.status,
        started_at=row.started_at,
        finished_at=row.finished_at,
        error_summary=row.error_summary,
        steps=[
            {
                "id": s.id,
                "node_key": s.node_key,
                "sequence": s.sequence,
                "status": s.status,
                "started_at": s.started_at,
                "finished_at": s.finished_at,
                "output": s.output_json,
                "error": s.error_text,
            }
            for s in steps
        ],
    )


@app.get(
    "/v1/workflows/{workflow_id}/executions",
    response_model=list[ExecutionOut],
    tags=["executions"],
)
def workflow_executions(
    workflow_id: str,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    if (
        session.scalar(
            select(Workflow.id).where(
                Workflow.id == workflow_id, Workflow.workspace_id == principal.workspace_id
            )
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Workflow not found")
    rows = session.scalars(
        select(Execution)
        .where(
            Execution.workflow_id == workflow_id,
            Execution.workspace_id == principal.workspace_id,
        )
        .order_by(Execution.created_at.desc())
        .limit(50)
    )
    result = []
    for execution in rows:
        steps = session.scalars(
            select(ExecutionStep)
            .where(
                ExecutionStep.execution_id == execution.id,
                ExecutionStep.workspace_id == principal.workspace_id,
            )
            .order_by(ExecutionStep.sequence)
        )
        result.append(
            ExecutionOut(
                id=execution.id,
                workflow_id=execution.workflow_id,
                workflow_version_id=execution.workflow_version_id,
                approval_id=execution.approval_id,
                status=execution.status,
                started_at=execution.started_at,
                finished_at=execution.finished_at,
                error_summary=execution.error_summary,
                steps=[
                    {
                        "id": step.id,
                        "node_key": step.node_key,
                        "sequence": step.sequence,
                        "status": step.status,
                        "started_at": step.started_at,
                        "finished_at": step.finished_at,
                        "output": step.output_json,
                        "error": step.error_text,
                    }
                    for step in steps
                ],
            )
        )
    return result


@app.get("/v1/tools", response_model=list[ToolOut], tags=["tools"])
def tools(_: Principal = Depends(current_principal)):
    return [ToolOut(tool_key=key, **value) for key, value in TOOL_CATALOG.items()]


def _integration_context(session: Session, principal: Principal, connection: ToolIntegration | None):
    return ExecutionContext(
        session=session,
        principal=principal,
        settings=app.state.settings,
        connection=connection,
        credential_resolver=DEFAULT_CREDENTIAL_RESOLVER,
    )


def _connection_for_tool_key(session: Session, workspace_id: str, tool_key: str):
    return session.scalar(
        select(ToolIntegration).where(
            ToolIntegration.workspace_id == workspace_id,
            ToolIntegration.tool_key == tool_key,
        )
    )


def _provider_for_tool_key(tool_key: str):
    for capability in DEFAULT_REGISTRY.capabilities():
        registered = DEFAULT_REGISTRY.capability(capability.key)
        if registered.integration_key == tool_key:
            return DEFAULT_REGISTRY.connector_for(capability.provider_key)
    return None


def _invalidate_connection_approvals(session: Session, principal: Principal, tool_key: str) -> None:
    for approval in session.scalars(
        select(ApprovalRequest).where(
            ApprovalRequest.workspace_id == principal.workspace_id,
            ApprovalRequest.status.in_(("pending", "approved")),
        )
    ):
        if tool_key in (approval.integration_snapshot_json or {}):
            approval.status = "invalidated"


@app.get(
    "/v1/integrations/catalog",
    response_model=list[IntegrationProviderOut],
    tags=["integrations"],
)
def integration_catalog(_: Principal = Depends(current_principal)):
    rows = []
    for manifest in DEFAULT_REGISTRY.catalog_manifests():
        rows.append(
            IntegrationProviderOut(
                provider_key=manifest.provider_key,
                display_name=manifest.display_name,
                category=manifest.category,
                description=manifest.description,
                connector_version=manifest.connector_version,
                authentication_method=manifest.authentication_method,
                documentation_url=manifest.documentation_url,
                connection_required=manifest.connection_required,
                implemented=manifest.implemented,
                capabilities=[
                    IntegrationCapabilityOut(**capability.model_dump(mode="json"))
                    for capability in manifest.capabilities
                ],
                configure_endpoint=manifest.configure_endpoint,
                test_endpoint=manifest.test_endpoint,
                disconnect_endpoint=manifest.disconnect_endpoint,
            )
        )
    return rows


@app.get(
    "/v1/integrations/connections",
    response_model=list[IntegrationConnectionOut],
    tags=["integrations"],
)
def integration_connections(
    principal: Principal = Depends(current_principal), session: Session = Depends(get_session)
):
    connections = []
    for manifest in DEFAULT_REGISTRY.manifests():
        if not manifest.connection_required:
            continue
        capability = manifest.capabilities[0]
        tool_key = DEFAULT_REGISTRY.capability(capability.key).integration_key
        row = _connection_for_tool_key(session, principal.workspace_id, tool_key)
        connector = DEFAULT_REGISTRY.connector_for(manifest.provider_key)
        health = connector.connection_status(_integration_context(session, principal, row))
        connections.append(
            IntegrationConnectionOut(
                provider_key=manifest.provider_key,
                integration_id=row.id if row else None,
                display_name=manifest.display_name,
                status=health.status,
                authentication_method=manifest.authentication_method,
                channel_label=row.config_json.get("channel_label") if row else None,
                last_tested_at=(
                    datetime.fromisoformat(row.config_json["last_tested_at"])
                    if row and row.config_json.get("last_tested_at")
                    else None
                ),
                supported_capabilities=[item.key for item in manifest.capabilities],
            )
        )
    return connections


@app.get(
    "/v1/integrations/{connection_id}/activity",
    tags=["integrations"],
)
def integration_activity(
    connection_id: str,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    row = session.scalar(
        select(ToolIntegration).where(
            ToolIntegration.id == connection_id,
            ToolIntegration.workspace_id == principal.workspace_id,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Integration connection not found")
    events = session.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.workspace_id == principal.workspace_id,
            AuditEvent.resource_type == "integration",
            AuditEvent.resource_id == row.id,
            AuditEvent.action.like("integration.%"),
        )
        .order_by(AuditEvent.created_at.desc())
        .limit(50)
    )
    return [
        {
            "schema_version": "v1",
            "action": event.action,
            "created_at": event.created_at,
        }
        for event in events
    ]


@app.get("/v1/integrations", response_model=list[IntegrationStatusOut], tags=["integrations"])
def integration_status(
    principal: Principal = Depends(current_principal), session: Session = Depends(get_session)
):
    connections = integration_connections(principal, session)
    return [
        IntegrationStatusOut(
            tool_key=DEFAULT_REGISTRY.capability("slack.message.send").integration_key,
            display_name=item.display_name,
            status=item.status,
            channel_label=item.channel_label,
            last_tested_at=item.last_tested_at,
        )
        for item in connections
        if item.provider_key == "slack"
    ]


@app.post(
    "/v1/integrations/slack/connect", response_model=IntegrationStatusOut, tags=["integrations"]
)
def connect_slack(
    data: SlackConnectRequest,
    request: Request,
    principal: Principal = Depends(require_admin),
    session: Session = Depends(get_session),
):
    webhook = request.app.state.settings.slack_webhook_url
    if not webhook:
        raise HTTPException(
            status_code=503,
            detail="Configure GEVAX_SLACK_WEBHOOK_URL locally, then restart the API",
        )
    if not valid_slack_webhook(webhook):
        raise HTTPException(status_code=503, detail="Configured Slack webhook URL is invalid")
    tool_key = DEFAULT_REGISTRY.capability("slack.message.send").integration_key
    row = _connection_for_tool_key(session, principal.workspace_id, tool_key)
    if row is None:
        row = ToolIntegration(
            workspace_id=principal.workspace_id,
            tool_key="slack.webhook",
            display_name="Slack Incoming Webhook",
        )
        session.add(row)
    row.enabled = True
    row.credential_ref = "env:GEVAX_SLACK_WEBHOOK_URL"
    row.config_json = {
        "channel_label": data.channel_label,
        "credential_fingerprint": slack_fingerprint(webhook),
    }
    session.flush()
    # Existing approvals were reviewed against a different integration configuration.
    _invalidate_connection_approvals(session, principal, tool_key)
    audit(
        session,
        principal,
        "integration.connected",
        "integration",
        row.id,
        {"provider": "slack", "channel_label": data.channel_label},
    )
    session.commit()
    return IntegrationStatusOut(
        tool_key=row.tool_key,
        display_name=row.display_name,
        status="configured",
        channel_label=data.channel_label,
    )


@app.post("/v1/integrations/slack/test", response_model=IntegrationTestOut, tags=["integrations"])
def test_slack_connection(
    principal: Principal = Depends(require_admin),
    session: Session = Depends(get_session),
):
    tool_key = DEFAULT_REGISTRY.capability("slack.message.send").integration_key
    row = session.scalar(
        select(ToolIntegration).where(
            ToolIntegration.workspace_id == principal.workspace_id,
            ToolIntegration.tool_key == tool_key,
            ToolIntegration.enabled.is_(True),
        )
    )
    if not row:
        raise HTTPException(
            status_code=409,
            detail="Connect Slack using the configured local credential before testing",
        )
    try:
        result = DEFAULT_REGISTRY.connector_for("slack").test_connection(
            _integration_context(session, principal, row)
        )
    except IntegrationFailure as exc:
        row.config_json = {
            **row.config_json,
            "last_test_error": exc.code,
            "last_test_at": datetime.now(UTC).isoformat(),
        }
        row.config_json.pop("last_tested_at", None)
        _invalidate_connection_approvals(session, principal, tool_key)
        audit(
            session,
            principal,
            "integration.test_failed",
            "integration",
            row.id,
            {"provider": "slack", "error_code": exc.code, "http_status": exc.status_code},
        )
        session.commit()
        raise HTTPException(status_code=502, detail=exc.message) from None
    row.config_json = {
        **{key: value for key, value in row.config_json.items() if key not in {"last_test_error", "last_test_at"}},
        "last_tested_at": datetime.now(UTC).isoformat(),
    }
    audit(
        session,
        principal,
        "integration.test_succeeded",
        "integration",
        row.id,
        {"provider": "slack", "http_status": result.status_code, "duration_ms": result.duration_ms},
    )
    session.commit()
    return IntegrationTestOut(
        status="ok",
        provider="slack",
        http_status=result.status_code,
        duration_ms=result.duration_ms,
    )


@app.post(
    "/v1/integrations/{connection_id}/test",
    response_model=IntegrationTestOut,
    tags=["integrations"],
)
def test_integration_connection(
    connection_id: str,
    principal: Principal = Depends(require_admin),
    session: Session = Depends(get_session),
):
    row = session.scalar(
        select(ToolIntegration).where(
            ToolIntegration.id == connection_id,
            ToolIntegration.workspace_id == principal.workspace_id,
            ToolIntegration.enabled.is_(True),
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Integration connection not found")
    provider = _provider_for_tool_key(row.tool_key)
    if provider is None:
        raise HTTPException(status_code=409, detail="Connection provider is not implemented")
    try:
        result = provider.test_connection(
            _integration_context(session, principal, row)
        )
    except UnsupportedConnectorOperation:
        raise HTTPException(status_code=409, detail="Connection test is not supported") from None
    except IntegrationFailure as exc:
        row.config_json = {
            **row.config_json,
            "last_test_error": exc.code,
            "last_test_at": datetime.now(UTC).isoformat(),
        }
        row.config_json.pop("last_tested_at", None)
        _invalidate_connection_approvals(session, principal, row.tool_key)
        audit(session, principal, "integration.test_failed", "integration", row.id,
              {"provider": provider.manifest.provider_key, "error_code": exc.code, "http_status": exc.status_code})
        session.commit()
        raise HTTPException(status_code=502, detail=exc.message) from None
    row.config_json = {
        **{key: value for key, value in row.config_json.items() if key not in {"last_test_error", "last_test_at"}},
        "last_tested_at": datetime.now(UTC).isoformat(),
    }
    audit(session, principal, "integration.test_succeeded", "integration", row.id,
          {"provider": provider.manifest.provider_key, "http_status": result.status_code,
           "duration_ms": result.duration_ms})
    session.commit()
    return IntegrationTestOut(
        status="ok", provider=provider.manifest.provider_key,
        http_status=result.status_code, duration_ms=result.duration_ms
    )


@app.delete("/v1/integrations/slack", tags=["integrations"])
def disconnect_slack(
    principal: Principal = Depends(require_admin), session: Session = Depends(get_session)
):
    tool_key = DEFAULT_REGISTRY.capability("slack.message.send").integration_key
    row = _connection_for_tool_key(session, principal.workspace_id, tool_key)
    if row:
        DEFAULT_REGISTRY.connector_for("slack").disconnect(
            _integration_context(session, principal, row)
        )
        _invalidate_connection_approvals(session, principal, tool_key)
        audit(
            session,
            principal,
            "integration.disconnected",
            "integration",
            row.id,
            {"provider": "slack"},
        )
        session.commit()
    return {"status": "disconnected", "provider": "slack"}


@app.delete("/v1/integrations/{connection_id}", tags=["integrations"])
def disconnect_integration_connection(
    connection_id: str,
    principal: Principal = Depends(require_admin),
    session: Session = Depends(get_session),
):
    row = session.scalar(
        select(ToolIntegration).where(
            ToolIntegration.id == connection_id,
            ToolIntegration.workspace_id == principal.workspace_id,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Integration connection not found")
    provider = _provider_for_tool_key(row.tool_key)
    if provider is None:
        raise HTTPException(status_code=409, detail="Connection provider is not implemented")
    provider.disconnect(_integration_context(session, principal, row))
    _invalidate_connection_approvals(session, principal, row.tool_key)
    audit(session, principal, "integration.disconnected", "integration", row.id,
          {"provider": provider.manifest.provider_key})
    session.commit()
    return {"schema_version": "v1", "status": "disconnected", "provider": provider.manifest.provider_key}


@app.get("/v1/monitoring/summary", tags=["monitoring"])
def monitoring_summary(
    principal: Principal = Depends(require_admin), session: Session = Depends(get_session)
):
    since = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    executions = list(
        session.scalars(
            select(Execution).where(
                Execution.workspace_id == principal.workspace_id, Execution.created_at >= since
            )
        )
    )
    return {
        "window_start": since,
        "executions": {
            "total": len(executions),
            "succeeded": sum(e.status == "succeeded" for e in executions),
            "failed": sum(e.status == "failed" for e in executions),
        },
        "integrations": [
            item.model_dump(mode="json") for item in integration_status(principal, session)
        ],
    }


@app.get("/v1/tasks", response_model=list[TaskOut], tags=["tasks"])
def tasks(
    principal: Principal = Depends(current_principal), session: Session = Depends(get_session)
):
    return [
        TaskOut(id=row.id, title=row.title, description=row.description)
        for row in list_tasks(session, principal.workspace_id)
    ]
