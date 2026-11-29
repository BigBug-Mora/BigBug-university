import os
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from project.services.property.actor import NO_STORE, Actor, ActorAuthentication
from project.services.property.buyer_evidence import buyer_evidence_routes
from project.services.property.disclosures import disclosure_routes
from project.services.property.engagement import EngagementResolver
from project.services.property.inspection import inspection_routes, read_revision_facts
from project.services.property.showcase_jobs import showcase_job_routes
from project.services.property.routes import listing_routes, published_routes
from project.services.property.seller_proposals import proposal_routes
from project.services.property.database import owned_listing, transaction
from project.shared.cognito import CognitoVerifier
from project.shared.inspection_context import InspectionFact
from project.shared.service_auth import ServiceAuthenticator
from project.shared.seller_chat import PREPARATION_PATH, Preparation


class AccountIdentity(BaseModel):
    account_id: UUID


def build_app(authentication: ActorAuthentication | None = None) -> FastAPI:
    app = FastAPI(title="EstateFlow Property Service")

    @app.middleware("http")
    async def draft_cache_policy(request: Request, call_next):
        response = await call_next(request)
        if (request.url.path.split("/", 2)[1:2] in (["listings"], ["published-listings"])
                or request.url.path.endswith(("/inspection-context", "/showcase-context", "/seller-preparation"))
                or "/seller-preparation/proposals/" in request.url.path
                or "/showcase-results/" in request.url.path
                or request.url.path.startswith("/internal/")):
            response.headers.update(NO_STORE)
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError):
        # Framework validation can include submitted values, including private details.
        return JSONResponse({"detail": "Check the requested fields and their types."},
                            status_code=422, headers=NO_STORE)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    def require_frontend_actor(request: Request) -> Actor:
        if authentication is None:
            raise HTTPException(503, "Service unavailable", headers=NO_STORE)
        return authentication.require(request, {"frontend"})

    def require_search_actor(request: Request) -> Actor:
        if authentication is None:
            raise HTTPException(503, "Service unavailable", headers=NO_STORE)
        return authentication.require(request, {"frontend", "agent"})

    @app.get("/internal/identity/me")
    def identity(
        actor: Annotated[Actor, Depends(require_frontend_actor)],
        response: Response,
    ) -> AccountIdentity:
        response.headers.update(NO_STORE)
        return AccountIdentity(account_id=actor.account_id)

    @app.get("/internal/listings/{listing_id}/revisions/{revision_id}")
    def agent_revision(listing_id: UUID, revision_id: UUID, request: Request, response: Response,
                       include_showcase: bool = False):
        if authentication is None:
            raise HTTPException(503, "Service unavailable", headers=NO_STORE)
        actor = authentication.require(request, {"agent"})
        with transaction() as db:
            listing = owned_listing(db, listing_id, actor.account_id)
            row = db.execute("SELECT id FROM property.listing_revisions WHERE listing_id=%s AND id=%s",
                             (listing_id, revision_id)).fetchone()
            if not row:
                raise HTTPException(404, "Revision unavailable", headers=NO_STORE)
        response.headers.update(NO_STORE)
        result = {"listing_id": listing_id, "listing_revision_id": revision_id}
        if include_showcase:
            result["expected_showcase_id"] = listing["current_showcase_id"]
        return result

    @app.get(PREPARATION_PATH)
    def seller_preparation(listing_id: UUID, request: Request) -> Preparation:
        if authentication is None:
            raise HTTPException(503, "Service unavailable", headers=NO_STORE)
        actor = authentication.require(request, {"agent"})
        with transaction() as db:
            listing = owned_listing(db, listing_id, actor.account_id)
            revision_id = listing["current_draft_revision_id"]
            property_type, facts = read_revision_facts(db, listing_id, revision_id)
            price = db.execute("""
                SELECT entered_price, currency, price_area_unit, price_negotiable, standard_fact_evidence
                FROM property.listing_revisions WHERE listing_id=%s AND id=%s
            """, (listing_id, revision_id)).fetchone()
        for key in ("entered_price", "price_negotiable"):
            value = price[key]
            if value is None:
                facts[key] = InspectionFact(state="unknown")
            else:
                evidence = price["standard_fact_evidence"].get(key, {})
                facts[key] = InspectionFact(state="known", source_kind="seller",
                    value=str(value) if key == "entered_price" else value,
                    unit=price["currency"] if key == "entered_price" else None,
                    approximate=evidence.get("approximate"))
        return Preparation(listing_id=listing_id, revision_id=revision_id, property_type=property_type, facts=facts,
                           price_area_unit=price["price_area_unit"])

    app.include_router(listing_routes(require_frontend_actor))
    app.include_router(published_routes(require_frontend_actor, require_search_actor))
    app.include_router(inspection_routes(authentication))
    app.include_router(showcase_job_routes(authentication))
    app.include_router(proposal_routes(authentication))
    app.include_router(buyer_evidence_routes(authentication))
    app.include_router(disclosure_routes(authentication))
    return app


def create_app() -> FastAPI:
    engagement_origin = os.getenv("ESTATEFLOW_ENGAGEMENT_BASE_URL")
    frontend_token = os.getenv("ESTATEFLOW_FRONTEND_TO_PROPERTY_TOKEN")
    engagement_token = os.getenv("ESTATEFLOW_PROPERTY_TO_ENGAGEMENT_TOKEN")
    if not any((engagement_origin, frontend_token, engagement_token)):
        return build_app()
    if not all((engagement_origin, frontend_token, engagement_token)):
        raise ValueError("Configure Property's Engagement origin and both service credentials.")
    if frontend_token == engagement_token or not engagement_token.isascii():
        raise ValueError("Configure distinct ASCII service credentials for Property.")

    callers = {"frontend": frontend_token}
    if os.getenv("ESTATEFLOW_AGENT_TO_PROPERTY_TOKEN"):
        callers["agent"] = os.environ["ESTATEFLOW_AGENT_TO_PROPERTY_TOKEN"]
    if engagement_caller_token := os.getenv("ESTATEFLOW_ENGAGEMENT_TO_PROPERTY_TOKEN"):
        if engagement_caller_token in (frontend_token, engagement_token):
            raise ValueError("Configure a distinct credential for Engagement disclosure reads.")
        callers["engagement"] = engagement_caller_token
    if worker_token := os.getenv("ESTATEFLOW_WORKER_TO_PROPERTY_TOKEN"):
        if worker_token == engagement_token:
            raise ValueError("Configure a distinct credential for inspection reads.")
        callers["inspection-worker"] = worker_token
    if showcase_token := os.getenv("ESTATEFLOW_SHOWCASE_WORKER_TO_PROPERTY_TOKEN"):
        if showcase_token == engagement_token:
            raise ValueError("Configure a distinct credential for showcase jobs.")
        callers["showcase-worker"] = showcase_token
    return build_app(ActorAuthentication(
        CognitoVerifier(
            os.environ["ESTATEFLOW_COGNITO_ISSUER"],
            os.environ["ESTATEFLOW_COGNITO_CLIENT_ID"],
            allow_insecure_http=os.getenv("ESTATEFLOW_TEST_ALLOW_HTTP_ISSUER") == "1",
        ),
        ServiceAuthenticator(callers),
        EngagementResolver(engagement_origin, engagement_token),
    ))
