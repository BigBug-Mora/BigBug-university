"""Durable HTTP acceptance, independent of RabbitMQ availability."""
import os
from uuid import UUID
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from project.shared.cognito import CognitoVerifier
from project.shared.inquiries import ConfirmInquiry
from project.shared.service_auth import ServiceAuthenticator
from .anthropic_messages import AnthropicMessages, DEFAULT_MODEL
from .clients import Authentication, Services
from .buyer_chat import ChatTurnRequest, OpenChatRequest, chat_with, open_buyer_chat, submit_buyer_turn
from .buyer_inquiries import confirm_buyer_inquiry
from .buyer_search import BuyerSearchRequest, buyer_search, interpret_with
from .chat_fixture import decide_chat_fixture
from .config import Settings
from .db import transaction
from .models import SubmitJob
from .search_fixture import interpret_fixture
from .seller_chat import seller_routes
from .seller_inquiry_answers import inquiry_review_routes
from .seller_workflow import configured_reply
from . import jobs


def build_app(settings, authentication, services, interpret_search=None, decide_chat=None, *,
              seller_reply=configured_reply):
    app = FastAPI(title="EstateFlow Agent API")

    @app.middleware("http")
    async def no_store(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, error):
        if request.url.path == "/buyer/search":
            detail = "Check the search query."
        elif request.url.path.startswith("/buyer/chats"):
            detail = "Check the chat request parameters."
        elif "/seller-chat" in request.url.path:
            detail = "Check the chat parameters."
        else:
            detail = "Check the job parameters."
        return JSONResponse({"detail": detail}, status_code=422)

    @app.exception_handler(SQLAlchemyError)
    async def unavailable(request, error):
        return JSONResponse({"detail": "Job store unavailable"}, status_code=503)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    def require(request: Request):
        return authentication.require(request)

    app.include_router(seller_routes(require, services, seller_reply))
    app.include_router(inquiry_review_routes(require, services))

    @app.post("/buyer/search")
    def search(command: BuyerSearchRequest, actor=Depends(require)):
        return buyer_search(settings, services, interpret_search, actor, command.query)

    @app.post("/buyer/chats")
    def open_chat(command: OpenChatRequest, actor=Depends(require)):
        return open_buyer_chat(services, actor, command.listing_id)

    @app.post("/buyer/chats/{conversation_id}/turns")
    def chat_turn(conversation_id: UUID, command: ChatTurnRequest, actor=Depends(require)):
        return submit_buyer_turn(settings, services, decide_chat, actor, conversation_id, command)

    @app.post("/buyer/chats/{conversation_id}/inquiry-offers/{offer_id}/confirm")
    def confirm_inquiry(conversation_id: UUID, offer_id: UUID, command: ConfirmInquiry, actor=Depends(require)):
        return confirm_buyer_inquiry(services, decide_chat, actor, conversation_id, offer_id, command)

    @app.post("/jobs", status_code=202)
    def submit(command: SubmitJob, actor=Depends(require)):
        expected = services.require_revision(actor, command)
        with transaction(settings) as db:
            return jobs.accept(db, settings, actor.account_id, command, expected_showcase_id=expected)

    @app.get("/jobs/{job_id}")
    def get(job_id: UUID, actor=Depends(require)):
        with transaction(settings) as db:
            return jobs.status(db, job_id, actor.account_id)

    @app.get("/listings/{listing_id}/showcase-job")
    def latest_showcase(listing_id: UUID, actor=Depends(require)):
        with transaction(settings) as db:
            return jobs.latest_showcase(db, listing_id, actor.account_id, settings.execution_scope)

    @app.get("/listings/{listing_id}/inspection-job")
    def latest_inspection(listing_id: UUID, actor=Depends(require)):
        with transaction(settings) as db:
            return jobs.latest_inspection(db, listing_id, actor.account_id, settings.execution_scope)

    return app


def create_app():
    settings = Settings.from_env()
    services = Services(os.environ["ESTATEFLOW_ENGAGEMENT_BASE_URL"], os.environ["ESTATEFLOW_PROPERTY_BASE_URL"],
                        os.environ["ESTATEFLOW_AGENT_TO_ENGAGEMENT_TOKEN"], os.environ["ESTATEFLOW_AGENT_TO_PROPERTY_TOKEN"])
    authentication = Authentication(CognitoVerifier(os.environ["ESTATEFLOW_COGNITO_ISSUER"],
        os.environ["ESTATEFLOW_COGNITO_CLIENT_ID"], allow_insecure_http=os.getenv("ESTATEFLOW_TEST_ALLOW_HTTP_ISSUER") == "1"),
        ServiceAuthenticator({"frontend": os.environ["ESTATEFLOW_FRONTEND_TO_AGENT_TOKEN"]}), services)
    api_key = os.getenv("ANTHROPIC_API_KEY")
    model_id = os.getenv("ESTATEFLOW_ANTHROPIC_MODEL") or DEFAULT_MODEL
    model = AnthropicMessages(api_key, model_id) if api_key else None
    interpret_search = interpret_with(model) if model else None
    decide_chat = chat_with(model) if model else None
    if (os.getenv("ESTATEFLOW_TEST_SEARCH_PROVIDER") == "1"
            and os.getenv("ESTATEFLOW_TEST_ALLOW_HTTP_ISSUER") == "1"
            and os.environ["ESTATEFLOW_COGNITO_ISSUER"] == "http://identity-fixture:47121"):
        interpret_search = interpret_fixture
        decide_chat = decide_chat_fixture
    return build_app(settings, authentication, services, interpret_search, decide_chat)
