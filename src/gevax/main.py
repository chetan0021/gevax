"""FastAPI composition root: route adapters delegate to services."""

import hashlib
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import unquote

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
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
    IntegrationConnectRequest,
    IntegrationProviderOut,
    IntegrationStatusOut,
    IntegrationTestOut,
    KnowledgeDocumentCreate,
    KnowledgeDocumentOut,
    KnowledgeSearchResponse,
    KnowledgeSourceOut,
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
from gevax.document_intelligence import (
    MAX_UPLOAD_BYTES,
    DocumentExtractionError,
    ExtractedPage,
    extract_document,
)
from gevax.embeddings import EmbeddingError, FastEmbedder
from gevax.integration_framework import (
    DEFAULT_CREDENTIAL_RESOLVER,
    DEFAULT_REGISTRY,
    EnvironmentConnector,
    ExecutionContext,
    UnsupportedConnectorOperation,
)
from gevax.integrations import (
    IntegrationFailure,
    slack_fingerprint,
    valid_slack_webhook,
)
from gevax.knowledge_service import delete_document, index_document, reindex_document
from gevax.models import (
    Agent,
    ApprovalRequest,
    AuditEvent,
    ConversationMessage,
    Execution,
    ExecutionStep,
    KnowledgeDocument,
    ToolIntegration,
    User,
    VoiceSession,
    Workflow,
    WorkflowVersion,
    Workspace,
    WorkspaceTask,
)
from gevax.security import Principal, current_principal, issue_token, require_admin, resolve_demo_owner, verify_password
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
app.state.knowledge_embedder = FastEmbedder()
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
                {
                    "loc": error.get("loc", ()),
                    "msg": error.get("msg", "Invalid request"),
                    "type": error.get("type", "value_error"),
                }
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


@app.post("/v1/auth/demo-session", response_model=TokenResponse, tags=["auth"])
def demo_session(request: Request, response: Response, session: Session = Depends(get_session)):
    settings = request.app.state.settings
    if settings.environment != "development" or not settings.single_user_mode:
        raise HTTPException(status_code=404, detail="Not found")
    user = resolve_demo_owner(session, settings)
    token = issue_token(user, settings)
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        key="gevax_session",
        value=token,
        httponly=True,
        samesite="lax",
        secure=is_https,
        max_age=settings.token_ttl_seconds,
        path="/",
    )
    return TokenResponse(
        access_token=token,
        expires_in=settings.token_ttl_seconds,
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


@app.get("/v1/workspaces", tags=["workspaces"])
def list_workspaces(
    principal: Principal = Depends(current_principal), session: Session = Depends(get_session)
):
    rows = session.scalars(select(Workspace).order_by(Workspace.created_at)).all()
    return [
        {
            "id": row.id,
            "name": row.name,
            "created_at": row.created_at.isoformat() if hasattr(row.created_at, "isoformat") else str(row.created_at),
            "is_current": row.id == principal.workspace_id,
        }
        for row in rows
    ]


@app.post("/v1/workspaces/plan", tags=["workspaces"])
def plan_workspace(
    data: dict,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    request_text = (data.get("request") or data.get("prompt") or "").strip()
    if not request_text:
        request_text = "Operational Workspace"
    clean_name = request_text.replace("Create a workspace for", "").replace("create a workspace for", "").strip()
    clean_name = clean_name.replace("Create workspace for", "").replace("create workspace for", "").strip()
    clean_name = clean_name.strip(" .?!\"'")
    if not clean_name:
        clean_name = "New Enterprise Workspace"
    workspace_name = " ".join(word.capitalize() for word in clean_name.split()[:5])

    # Truthfully determine usable vs unavailable capabilities from real integration state
    connections = integration_connections(principal, session)
    conn_by_key = {c.provider_key: c for c in connections}

    selected_capabilities = [
        {
            "key": "workspace.task.create",
            "display_name": "Workspace Task Automation",
            "provider": "gevax.workspace",
            "status": "available",
        },
        {
            "key": "knowledge.retrieval",
            "display_name": "Workspace Knowledge Base",
            "provider": "gevax.knowledge",
            "status": "available",
        },
    ]
    unavailable_capabilities = []

    for entry in DEFAULT_REGISTRY.catalog_manifests():
        pkey = entry.provider_key
        if pkey == "gevax.workspace":
            continue
        conn = conn_by_key.get(pkey)
        conn_status = conn.status if conn else ("not_configured" if entry.implemented else "catalogue_only")
        if entry.implemented and conn_status in {"configured", "connected"}:
            for cap in entry.capabilities:
                selected_capabilities.append({
                    "key": cap.key,
                    "display_name": cap.display_name,
                    "provider": pkey,
                    "status": conn_status,
                })
        elif entry.implemented:
            unavailable_capabilities.append({
                "provider": pkey,
                "display_name": entry.display_name,
                "status": conn_status,
                "reason": "Credentials not configured or connection disabled.",
            })
        else:
            unavailable_capabilities.append({
                "provider": pkey,
                "display_name": entry.display_name,
                "status": "catalogue_only",
                "reason": "Catalogue entry only; backend adapter not implemented.",
            })

    return {
        "workspace_name": workspace_name,
        "stated_purpose": f"Dedicated workspace established for {request_text.lower()}",
        "identified_requirements": [
            "Tenant data isolation and workspace boundaries",
            "Audit event stream and approval enforcement",
            "Operational task dispatch and knowledge indexing",
        ],
        "selected_capabilities": selected_capabilities,
        "unavailable_capabilities": unavailable_capabilities,
        "stages": [
            {"id": "prepare_plan", "label": "Plan & Capability Check", "status": "completed"},
            {"id": "create_ws", "label": "Create Workspace in Database", "status": "pending"},
            {"id": "verify_db", "label": "Verify Database Persistence", "status": "pending"},
            {"id": "ready", "label": "Workspace Ready", "status": "pending"},
        ],
    }


@app.post("/v1/workspaces", status_code=201, tags=["workspaces"])
def create_workspace_route(
    data: dict,
    principal: Principal = Depends(require_admin),
    session: Session = Depends(get_session),
):
    name = (data.get("name") or "").strip()
    if not name or len(name) > 120:
        raise HTTPException(status_code=400, detail="Workspace name must be between 1 and 120 characters")

    existing = session.scalar(select(Workspace).where(Workspace.name == name))
    if existing:
        return {
            "id": existing.id,
            "name": existing.name,
            "created_at": existing.created_at.isoformat() if hasattr(existing.created_at, "isoformat") else str(existing.created_at),
            "is_current": existing.id == principal.workspace_id,
            "already_existed": True,
        }

    ws = Workspace(name=name)
    session.add(ws)
    session.flush()
    audit(
        session,
        principal,
        "workspace.created",
        "workspace",
        ws.id,
        {"name": name, "purpose": data.get("purpose")},
    )
    session.commit()
    return {
        "id": ws.id,
        "name": ws.name,
        "created_at": ws.created_at.isoformat() if hasattr(ws.created_at, "isoformat") else str(ws.created_at),
        "is_current": False,
        "already_existed": False,
    }


@app.post("/v1/workspaces/{workspace_id}/switch", tags=["workspaces"])
def switch_workspace(
    workspace_id: str,
    request: Request,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    target = session.get(Workspace, workspace_id)
    if not target:
        raise HTTPException(status_code=404, detail="Workspace not found")
    if request.app.state.settings.single_user_mode:
        user = session.get(User, principal.user_id)
        if user:
            user.workspace_id = target.id
            session.commit()
            return {"status": "switched", "workspace_id": target.id, "workspace_name": target.name}
    return {"status": "switched", "workspace_id": target.id, "workspace_name": target.name}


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
    request: Request,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    try:
        row, deduplicated = index_document(
            session,
            principal,
            title=data.title,
            pages=[ExtractedPage(None, data.content_text)],
            original_hash=hashlib.sha256(data.content_text.encode("utf-8")).hexdigest(),
            source_uri=data.source_uri,
            embedder=request.app.state.knowledge_embedder,
        )
    except SQLAlchemyError:
        session.rollback()
        raise knowledge_schema_unavailable() from None
    return knowledge_document_output(row, deduplicated=deduplicated)


def knowledge_document_output(row: KnowledgeDocument, *, deduplicated: bool = False):
    return KnowledgeDocumentOut(
        id=row.id,
        title=row.title,
        status=row.status,
        source_uri=row.source_uri,
        source_filename=row.source_filename,
        media_type=row.media_type,
        file_size_bytes=row.file_size_bytes,
        page_count=row.page_count,
        ingestion_error=row.ingestion_error,
        deduplicated=deduplicated,
    )


def knowledge_source_output(hit):
    return KnowledgeSourceOut(
        document_id=hit.document_id,
        title=hit.title,
        source_uri=hit.source_uri,
        source_filename=hit.source_filename,
        page_number=hit.page_number,
        chunk_index=hit.chunk_index,
        reference=hit.reference,
        score=max(-1.0, min(1.0, hit.score)),
        excerpt=hit.content,
    )


def knowledge_schema_unavailable() -> HTTPException:
    return HTTPException(
        status_code=503,
        detail="Knowledge storage is unavailable or its database migration is pending.",
    )


@app.post(
    "/v1/knowledge/documents/upload",
    response_model=KnowledgeDocumentOut,
    status_code=201,
    tags=["knowledge"],
)
async def upload_knowledge_document(
    request: Request,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    filename = unquote(request.headers.get("x-file-name", ""))
    title = unquote(request.headers.get("x-document-title", ""))[:240] or None
    data_buffer = bytearray()
    try:
        async for body_chunk in request.stream():
            if len(data_buffer) + len(body_chunk) > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413, detail="The document exceeds the 10 MiB upload limit."
                )
            data_buffer.extend(body_chunk)
        data = bytes(data_buffer)
        safe_name, pages, media_type = extract_document(filename, data)
    except DocumentExtractionError as exc:
        status_code = 413 if "limit" in str(exc).lower() or "too large" in str(exc).lower() else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    selected_title = (title or Path(safe_name).stem).strip()[:240]
    if not selected_title:
        raise HTTPException(status_code=422, detail="Document title cannot be empty.")
    try:
        row, deduplicated = index_document(
            session,
            principal,
            title=selected_title,
            pages=pages,
            original_hash=hashlib.sha256(data).hexdigest(),
            source_filename=safe_name,
            media_type=media_type,
            file_size_bytes=len(data),
            page_count=sum(page.page_number is not None for page in pages) or None,
            embedder=request.app.state.knowledge_embedder,
        )
    except SQLAlchemyError:
        session.rollback()
        raise knowledge_schema_unavailable() from None
    return knowledge_document_output(row, deduplicated=deduplicated)


@app.get("/v1/knowledge/documents", response_model=list[KnowledgeDocumentOut], tags=["knowledge"])
def list_knowledge_documents(
    principal: Principal = Depends(current_principal), session: Session = Depends(get_session)
):
    try:
        documents = session.scalars(
            select(KnowledgeDocument)
            .where(KnowledgeDocument.workspace_id == principal.workspace_id)
            .order_by(KnowledgeDocument.created_at.desc())
            .limit(100)
        )
        documents = list(documents)
    except SQLAlchemyError:
        session.rollback()
        raise knowledge_schema_unavailable() from None
    return [knowledge_document_output(row) for row in documents]


@app.delete("/v1/knowledge/documents/{document_id}", status_code=204, tags=["knowledge"])
def remove_knowledge_document(
    document_id: str,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    try:
        if not delete_document(session, principal, document_id):
            raise HTTPException(status_code=404, detail="Knowledge document not found")
    except SQLAlchemyError:
        session.rollback()
        raise knowledge_schema_unavailable() from None


@app.post(
    "/v1/knowledge/documents/{document_id}/reindex",
    response_model=KnowledgeDocumentOut,
    tags=["knowledge"],
)
def reindex_knowledge_document(
    document_id: str,
    request: Request,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    try:
        row = reindex_document(
            session,
            principal,
            document_id,
            embedder=request.app.state.knowledge_embedder,
        )
    except SQLAlchemyError:
        session.rollback()
        raise knowledge_schema_unavailable() from None
    if row is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    return knowledge_document_output(row)


@app.get("/v1/knowledge/search", response_model=KnowledgeSearchResponse, tags=["knowledge"])
def search_knowledge(
    request: Request,
    q: str = Query(min_length=2, max_length=120),
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    try:
        rows = retrieve_knowledge(
            session,
            principal.workspace_id,
            q,
            limit=10,
            embedder=request.app.state.knowledge_embedder,
        )
    except EmbeddingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SQLAlchemyError:
        session.rollback()
        raise knowledge_schema_unavailable() from None
    return KnowledgeSearchResponse(
        query=q,
        results=[knowledge_source_output(row) for row in rows],
    )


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

    search_text = "\n".join(turn["text"] for turn in turns if turn["role"] == "user")
    try:
        knowledge_hits = retrieve_knowledge(
            session,
            principal.workspace_id,
            search_text,
            limit=5,
            embedder=request.app.state.knowledge_embedder,
        )
    except EmbeddingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SQLAlchemyError:
        session.rollback()
        raise knowledge_schema_unavailable() from None
    knowledge_rows = [hit.as_context() for hit in knowledge_hits]
    knowledge_sources = [knowledge_source_output(hit) for hit in knowledge_hits]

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
            knowledge_sources=knowledge_sources,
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
            knowledge_sources=knowledge_sources,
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
        knowledge_sources=knowledge_sources,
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


@app.get("/v1/executions", tags=["executions"])
def list_workspace_executions(
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    """Return recent workflow executions for the active workspace."""
    rows = session.scalars(
        select(Execution)
        .where(Execution.workspace_id == principal.workspace_id)
        .order_by(Execution.created_at.desc())
        .limit(50)
    ).all()
    wf_names = {
        wf.id: wf.name
        for wf in session.scalars(
            select(Workflow).where(Workflow.workspace_id == principal.workspace_id)
        ).all()
    }
    output = []
    for execution in rows:
        steps = session.scalars(
            select(ExecutionStep)
            .where(
                ExecutionStep.execution_id == execution.id,
                ExecutionStep.workspace_id == principal.workspace_id,
            )
            .order_by(ExecutionStep.sequence)
        ).all()
        output.append({
            "id": execution.id,
            "workflow_id": execution.workflow_id,
            "workflow_name": wf_names.get(execution.workflow_id, "Workflow"),
            "workflow_version_id": execution.workflow_version_id,
            "approval_id": execution.approval_id,
            "status": execution.status,
            "started_at": execution.started_at.isoformat() if execution.started_at else None,
            "finished_at": execution.finished_at.isoformat() if execution.finished_at else None,
            "error_summary": execution.error_summary,
            "steps": [
                {
                    "id": step.id,
                    "node_key": step.node_key,
                    "sequence": step.sequence,
                    "status": step.status,
                    "started_at": step.started_at.isoformat() if step.started_at else None,
                    "finished_at": step.finished_at.isoformat() if step.finished_at else None,
                    "output": step.output_json,
                    "error": step.error_text,
                }
                for step in steps
            ],
        })
    return output


@app.get("/v1/tools", response_model=list[ToolOut], tags=["tools"])
def tools(_: Principal = Depends(current_principal)):
    return [ToolOut(tool_key=key, **value) for key, value in TOOL_CATALOG.items()]


def _integration_context(
    session: Session, principal: Principal, connection: ToolIntegration | None
):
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
                configuration_variables=manifest.configuration_variables,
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


@app.get("/v1/integrations/{connection_id}/executions", tags=["integrations"])
def integration_execution_history(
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
    try:
        manifest = DEFAULT_REGISTRY.connector_for(row.provider_key or "").manifest
    except IntegrationFailure:
        raise HTTPException(status_code=409, detail="Integration provider is not executable") from None
    capability_keys = {capability.key for capability in manifest.capabilities}
    history = []
    recent = session.scalars(
        select(Execution)
        .where(Execution.workspace_id == principal.workspace_id)
        .order_by(Execution.created_at.desc())
        .limit(100)
    )
    for execution in recent:
        version = session.get(WorkflowVersion, execution.workflow_version_id) if execution.workflow_version_id else None
        if version is None:
            continue
        node_keys = {
            node.get("key")
            for node in version.definition_json.get("nodes", [])
            if node.get("kind") in capability_keys
        }
        if not node_keys:
            continue
        steps = session.scalars(
            select(ExecutionStep).where(
                ExecutionStep.execution_id == execution.id,
                ExecutionStep.workspace_id == principal.workspace_id,
                ExecutionStep.node_key.in_(node_keys),
            )
        )
        step_statuses = [step.status for step in steps]
        uncertain = execution.status == "outcome_uncertain" or "outcome_uncertain" in step_statuses
        running = execution.status == "running" or "running" in step_statuses
        history.append({
            "schema_version": "v1",
            "execution_id": execution.id,
            "status": execution.status,
            "created_at": execution.created_at,
            "finished_at": execution.finished_at,
            "step_statuses": step_statuses,
            "reconciliation_required": uncertain or running,
            "recovery_note": (
                "Check the provider and execution details before retrying; GEVAX does not replay external actions."
                if uncertain or running else None
            ),
        })
        if len(history) >= 20:
            break
    return history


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
    row.provider_key = "slack"
    row.connection_status = "configured"
    row.last_health_at = None
    row.revision = (row.revision or 0) + 1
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


@app.post(
    "/v1/integrations/{provider_key}/connect",
    response_model=IntegrationStatusOut,
    tags=["integrations"],
)
def connect_environment_provider(
    provider_key: str,
    request: Request,
    data: IntegrationConnectRequest | None = None,
    principal: Principal = Depends(require_admin),
    session: Session = Depends(get_session),
):
    try:
        connector = DEFAULT_REGISTRY.connector_for(provider_key)
    except IntegrationFailure:
        raise HTTPException(status_code=404, detail="Integration provider is not executable") from None
    if not isinstance(connector, EnvironmentConnector):
        raise HTTPException(status_code=409, detail="Use the provider's documented connection flow")
    try:
        credential_ref, secret, public_config, label = connector.connection_configuration(
            request.app.state.settings
        )
    except IntegrationFailure as exc:
        raise HTTPException(status_code=503, detail=exc.message) from None
    capability = connector.manifest.capabilities[0]
    tool_key = DEFAULT_REGISTRY.capability(capability.key).integration_key
    row = _connection_for_tool_key(session, principal.workspace_id, tool_key)
    if row is None:
        row = ToolIntegration(
            workspace_id=principal.workspace_id,
            tool_key=tool_key,
            display_name=connector.manifest.display_name,
        )
        session.add(row)
    row.enabled = True
    row.credential_ref = credential_ref
    row.provider_key = provider_key
    row.connection_status = "configured"
    row.last_health_at = None
    row.revision = (row.revision or 0) + 1
    row.config_json = {
        **public_config,
        "channel_label": label,
        "credential_fingerprint": connector.connection_fingerprint(secret, public_config),
    }
    session.flush()
    _invalidate_connection_approvals(session, principal, tool_key)
    audit(
        session,
        principal,
        "integration.connected",
        "integration",
        row.id,
        {"provider": provider_key, "channel_label": label},
    )
    session.commit()
    return IntegrationStatusOut(
        tool_key=row.tool_key,
        display_name=row.display_name,
        status="configured",
        channel_label=label,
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
        row.connection_status = "error"
        row.last_health_at = datetime.now(UTC)
        row.revision += 1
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
        **{
            key: value
            for key, value in row.config_json.items()
            if key not in {"last_test_error", "last_test_at"}
        },
        "last_tested_at": datetime.now(UTC).isoformat(),
    }
    row.connection_status = "connected"
    row.last_health_at = datetime.now(UTC)
    row.revision += 1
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
        result = provider.test_connection(_integration_context(session, principal, row))
    except UnsupportedConnectorOperation:
        raise HTTPException(status_code=409, detail="Connection test is not supported") from None
    except IntegrationFailure as exc:
        row.connection_status = "error"
        row.last_health_at = datetime.now(UTC)
        row.revision += 1
        row.config_json = {
            **row.config_json,
            "last_test_error": exc.code,
            "last_test_at": datetime.now(UTC).isoformat(),
        }
        row.config_json.pop("last_tested_at", None)
        _invalidate_connection_approvals(session, principal, row.tool_key)
        audit(
            session,
            principal,
            "integration.test_failed",
            "integration",
            row.id,
            {
                "provider": provider.manifest.provider_key,
                "error_code": exc.code,
                "http_status": exc.status_code,
            },
        )
        session.commit()
        raise HTTPException(status_code=502, detail=exc.message) from None
    row.config_json = {
        **{
            key: value
            for key, value in row.config_json.items()
            if key not in {"last_test_error", "last_test_at"}
        },
        "last_tested_at": datetime.now(UTC).isoformat(),
    }
    row.connection_status = "connected"
    row.last_health_at = datetime.now(UTC)
    row.revision += 1
    audit(
        session,
        principal,
        "integration.test_succeeded",
        "integration",
        row.id,
        {
            "provider": provider.manifest.provider_key,
            "http_status": result.status_code,
            "duration_ms": result.duration_ms,
        },
    )
    session.commit()
    return IntegrationTestOut(
        status="ok",
        provider=provider.manifest.provider_key,
        http_status=result.status_code,
        duration_ms=result.duration_ms,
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
        row.connection_status = "disconnected"
        row.last_health_at = datetime.now(UTC)
        row.revision += 1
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
    row.connection_status = "disconnected"
    row.last_health_at = datetime.now(UTC)
    row.revision += 1
    _invalidate_connection_approvals(session, principal, row.tool_key)
    audit(
        session,
        principal,
        "integration.disconnected",
        "integration",
        row.id,
        {"provider": provider.manifest.provider_key},
    )
    session.commit()
    return {
        "schema_version": "v1",
        "status": "disconnected",
        "provider": provider.manifest.provider_key,
    }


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


def _require_local_eval_mode(request: Request) -> None:
    if request.app.state.settings.environment == "production":
        raise HTTPException(status_code=404, detail="Not found")


@app.get("/v1/evaluation/overview", tags=["evaluation"])
def evaluation_overview(request: Request, _: Principal = Depends(current_principal)):
    _require_local_eval_mode(request)
    from gevax.evaluation_lab import list_milestone_runs, load_dataset, load_voice_telemetry

    dataset = load_dataset()
    runs = list_milestone_runs()
    return {
        "dataset_version": dataset["dataset_version"],
        "dataset_case_count": len(dataset["cases"]),
        "dataset_cases": dataset["cases"],
        "voice_telemetry_count": len(load_voice_telemetry()),
        "latest_run": runs[0] if runs else None,
        "runs": [
            {
                "run_id": r["run_id"],
                "tested_at": r["tested_at"],
                "git_commit": r["git_commit"],
                "dataset_version": r["dataset_version"],
                "ps1_pct": r["scorecards"]["ps1"]["average_measured_pct"],
                "ps2_pct": r["scorecards"]["ps2"]["average_measured_pct"],
                "ps3_pct": r["scorecards"]["ps3"]["average_measured_pct"],
                "failures": len(r.get("failures") or []),
                "skipped": len(r.get("skipped") or []),
                "regression_status": (r.get("regression_comparison") or {}).get("status"),
            }
            for r in runs
        ],
    }


@app.post("/v1/evaluation/run", tags=["evaluation"])
def evaluation_run(
    request: Request,
    _: Principal = Depends(current_principal),
):
    _require_local_eval_mode(request)
    from gevax.evaluation_lab import run_evaluation_milestone

    return run_evaluation_milestone(request.app.state.settings)


@app.get("/v1/evaluation/runs", tags=["evaluation"])
def evaluation_runs(request: Request, _: Principal = Depends(current_principal)):
    _require_local_eval_mode(request)
    from gevax.evaluation_lab import list_milestone_runs

    return list_milestone_runs()


@app.get("/v1/evaluation/runs/{run_id}", tags=["evaluation"])
def evaluation_run_detail(run_id: str, request: Request, _: Principal = Depends(current_principal)):
    _require_local_eval_mode(request)
    from gevax.evaluation_lab import get_milestone_run

    run = get_milestone_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Evaluation run not found")
    return run


@app.post("/v1/evaluation/voice-telemetry", status_code=201, tags=["evaluation"])
def evaluation_voice_telemetry(
    data: dict,
    request: Request,
    _: Principal = Depends(current_principal),
):
    _require_local_eval_mode(request)
    from gevax.evaluation_lab import record_voice_telemetry

    return record_voice_telemetry(data)


@app.get("/v1/evaluation/export", tags=["evaluation"])
def evaluation_export(
    request: Request,
    run_id: str | None = None,
    _: Principal = Depends(current_principal),
):
    _require_local_eval_mode(request)
    from fastapi.responses import PlainTextResponse
    from gevax.evaluation_lab import export_evidence_markdown, get_milestone_run

    run = get_milestone_run(run_id) if run_id else None
    md = export_evidence_markdown(run)
    return PlainTextResponse(content=md, media_type="text/markdown; charset=utf-8")


# --- PS3: Frontline Case & Escalation (workspace-isolated, separate from general chat) ---

class FrontlineCaseCreate(BaseModel):
    customer_ref: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=2, max_length=200)
    priority: Literal["P1", "P2", "P3"] = "P2"
    summary: str = Field(min_length=2, max_length=2000)
    voice_session_id: str | None = Field(default=None, max_length=64)


class FrontlineCaseEscalate(BaseModel):
    escalation_note: str = Field(min_length=2, max_length=1200)
    notify_slack: bool = False


def _collect_cases(session: Session, workspace_id: str) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.workspace_id == workspace_id,
            AuditEvent.resource_type == "frontline_case",
        )
        .order_by(AuditEvent.created_at.asc())
    ).all()
    cases: dict[str, dict[str, Any]] = {}
    for row in rows:
        cid = row.resource_id
        if not cid:
            continue
        details = dict(row.details_json or {})
        if row.action == "frontline.case.created":
            cases[cid] = {
                "id": cid,
                "customer_ref": details.get("customer_ref", "Frontline Case"),
                "title": details.get("title", "Untitled case"),
                "priority": details.get("priority", "P2"),
                "summary": details.get("summary", ""),
                "task_id": details.get("task_id"),
                "voice_session_id": details.get("voice_session_id"),
                "status": "open",
                "escalation_note": None,
                "notification_status": None,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "updated_at": row.created_at.isoformat() if row.created_at else None,
            }
        elif row.action == "frontline.case.escalated" and cid in cases:
            cases[cid]["status"] = "escalated"
            cases[cid]["escalation_note"] = details.get("escalation_note")
            cases[cid]["notification_status"] = details.get("notification_status")
            cases[cid]["updated_at"] = row.created_at.isoformat() if row.created_at else None
    return sorted(cases.values(), key=lambda c: c.get("updated_at") or "", reverse=True)


@app.get("/v1/cases", tags=["frontline"])
def list_frontline_cases(
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    return _collect_cases(session, principal.workspace_id)


@app.post("/v1/cases", status_code=201, tags=["frontline"])
def create_frontline_case(
    data: FrontlineCaseCreate,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    task = WorkspaceTask(
        workspace_id=principal.workspace_id,
        created_by=principal.user_id,
        title=f"[{data.priority}] {data.title}"[:240],
        description=f"Customer/Site: {data.customer_ref}\nSummary: {data.summary}",
    )
    session.add(task)
    session.flush()
    case_id = task.id
    audit(
        session,
        principal,
        "frontline.case.created",
        "frontline_case",
        case_id,
        {
            "customer_ref": data.customer_ref,
            "title": data.title,
            "priority": data.priority,
            "summary": data.summary,
            "task_id": task.id,
            "voice_session_id": data.voice_session_id,
        },
    )
    session.commit()
    return _collect_cases(session, principal.workspace_id)[0]


@app.post("/v1/cases/{case_id}/escalate", tags=["frontline"])
def escalate_frontline_case(
    case_id: str,
    data: FrontlineCaseEscalate,
    request: Request,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    cases = {item["id"]: item for item in _collect_cases(session, principal.workspace_id)}
    case = cases.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Frontline case not found in this workspace")

    notification_status = "not_requested"
    if data.notify_slack:
        slack_url = request.app.state.settings.slack_webhook_url
        if not valid_slack_webhook(slack_url):
            notification_status = "not_configured"
        else:
            try:
                send_slack_message(
                    slack_url,
                    f"[GEVAX Escalation {case['priority']}] {case['title']} ({case['customer_ref']}): {data.escalation_note}",
                    request.app.state.settings.slack_timeout_seconds,
                )
                notification_status = "delivered"
            except Exception:  # noqa: BLE001
                notification_status = "failed"

    audit(
        session,
        principal,
        "frontline.case.escalated",
        "frontline_case",
        case_id,
        {
            "escalation_note": data.escalation_note,
            "notification_status": notification_status,
        },
    )
    session.commit()
    updated = {item["id"]: item for item in _collect_cases(session, principal.workspace_id)}[case_id]
    return updated


# --- Live Knowledge Mapping (PS1 Explainability, zero DB migration) ---

class KnowledgeMapGenerateRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)


@app.get("/v1/knowledge/maps", tags=["knowledge"])
def list_knowledge_maps(
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    rows = session.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.workspace_id == principal.workspace_id,
            AuditEvent.resource_type == "knowledge_map",
            AuditEvent.action == "knowledge.map.created",
        )
        .order_by(AuditEvent.created_at.desc())
        .limit(20)
    ).all()
    return [dict(row.details_json or {}) for row in rows if row.details_json]


@app.post("/v1/knowledge/maps/generate", status_code=201, tags=["knowledge"])
def generate_knowledge_map_route(
    data: KnowledgeMapGenerateRequest,
    request: Request,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
):
    from gevax.knowledge_map import build_knowledge_map

    try:
        hits = retrieve_knowledge(
            session,
            principal.workspace_id,
            data.query,
            limit=6,
            embedder=request.app.state.knowledge_embedder,
        )
    except EmbeddingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SQLAlchemyError:
        session.rollback()
        raise knowledge_schema_unavailable() from None

    hit_dicts = [
        {
            "title": h.title,
            "reference": h.reference,
            "score": round(h.score, 4),
            "content": h.content,
        }
        for h in hits
    ]
    graph = build_knowledge_map(data.query, hit_dicts)
    payload = graph.model_dump(mode="json")
    audit(session, principal, "knowledge.map.created", "knowledge_map", graph.id, payload)
    session.commit()
    return payload
