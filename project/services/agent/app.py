"""Durable HTTP acceptance, independent of RabbitMQ availability."""
import os
from uuid import UUID
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from project.shared.cognito import CognitoVerifier
from project.shared.service_auth import ServiceAuthenticator
from .clients import Authentication, Services
from .config import Settings
from .db import transaction
from .models import SubmitJob
from .seller_chat import seller_routes
from .seller_workflow import configured_reply
from . import jobs


def build_app(settings, authentication, services, *, seller_reply=configured_reply):
    app = FastAPI(title="EstateFlow Agent API")

    @app.middleware("http")
    async def no_store(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, error):
        detail = "Check the chat parameters." if "/seller-chat" in request.url.path else "Check the job parameters."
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
    return build_app(settings, authentication, services)
