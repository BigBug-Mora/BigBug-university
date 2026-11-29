"""Durable HTTP acceptance, independent of RabbitMQ availability."""
import os
from uuid import UUID
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from project.shared.cognito import CognitoVerifier
from project.shared.service_auth import ServiceAuthenticator
from .anthropic_messages import AnthropicMessages, DEFAULT_MODEL
from .clients import Authentication, Services
from .buyer_search import BuyerSearchRequest, buyer_search, interpret_with
from .config import Settings
from .db import transaction
from .models import SubmitJob
from .search_fixture import interpret_fixture
from . import jobs


def build_app(settings, authentication, services, interpret_search=None):
    app = FastAPI(title="EstateFlow Agent API")

    @app.middleware("http")
    async def no_store(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, error):
        detail = "Check the search query." if request.url.path == "/buyer/search" else "Check the job parameters."
        return JSONResponse({"detail": detail}, status_code=422)

    @app.exception_handler(SQLAlchemyError)
    async def unavailable(request, error):
        return JSONResponse({"detail": "Job store unavailable"}, status_code=503)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    def require(request: Request):
        return authentication.require(request)

    @app.post("/buyer/search")
    def search(command: BuyerSearchRequest, actor=Depends(require)):
        return buyer_search(settings, services, interpret_search, actor, command.query)

    @app.post("/jobs", status_code=202)
    def submit(command: SubmitJob, actor=Depends(require)):
        services.require_revision(actor, command)
        with transaction(settings) as db:
            return jobs.accept(db, settings, actor.account_id, command)

    @app.get("/jobs/{job_id}")
    def get(job_id: UUID, actor=Depends(require)):
        with transaction(settings) as db:
            return jobs.status(db, job_id, actor.account_id)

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
    interpret_search = interpret_with(AnthropicMessages(api_key, model_id)) if api_key else None
    if (os.getenv("ESTATEFLOW_TEST_SEARCH_PROVIDER") == "1"
            and os.getenv("ESTATEFLOW_TEST_ALLOW_HTTP_ISSUER") == "1"
            and os.environ["ESTATEFLOW_COGNITO_ISSUER"] == "http://identity-fixture:47121"):
        interpret_search = interpret_fixture
    return build_app(settings, authentication, services, interpret_search)
