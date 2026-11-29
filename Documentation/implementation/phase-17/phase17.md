# Phase 17 · Manual AWS release

Deploy a reviewed Git revision of the 7-container EstateFlow stack to **Amazon ECS on Fargate** in `ap-south-1` (Mumbai) against the shared AWS dependencies (`estateflow-postgres-dev` RDS, `estateflow-dev-photos-bigbug-mumbai` S3 bucket, and the shared Cognito User Pool), perform the local-to-hosted background job cutover, and verify all core user workflows from the hosted HTTPS URL.

[Roadmap](../roadmap.md) · [Repository layout](../repository-layout.md) · [Hosted deployment](../../mvp/teach-stack/tech-stack.md#4-final-aws-deployment) · [Cutover contract](../../mvp/database/contracts.md#background-jobs-and-hosted-cutover) · [Manual release](../../mvp/ci/cd/ci.md#manual-hosted-demo-release) · [Background jobs cutover](../../../infra/runbooks/background-jobs-cutover.md)

## Dependencies and progress

Phase 17 depends on Phase 15 (end-to-end release checks passing locally and in CI) and reuses the shared AWS dependencies provisioned in Phase 1.4.

- [ ] **17.1 · AWS foundation for ECS Fargate**. Create 4 Amazon ECR repositories (`estateflow-frontend`, `estateflow-property`, `estateflow-engagement`, `estateflow-agent`), an ECS cluster (`estateflow-hosted`) with ECS Service Connect (`estateflow.internal`), an Amazon EFS filesystem for `rabbitmq-data`, CloudWatch log groups, and AWS Secrets Manager entries.
- [ ] **17.2 · Networking, ALB/CloudFront TLS, and IAM roles**. Configure `estateflow-alb-sg`, `estateflow-ecs-frontend-sg`, and `estateflow-ecs-backend-sg`, allow TCP `5432` from `estateflow-ecs-backend-sg` on `estateflow-db`, provision the ALB and CloudFront distribution (`https://*.cloudfront.net`) for Cognito/Auth.js HTTPS, and create least-privilege per-service ECS Task Roles (S3 access scoped to `property-service` and `agent-worker` only).
- [ ] **17.3 · Shared AWS config updates and job cutover**. Register the hosted CloudFront callback/sign-out URLs in Cognito, update S3 CORS for the hosted origin, apply any pending Alembic migrations to `estateflow-postgres-dev` as `estateflow_migrator`, and drain/supersede local `agent.jobs` scopes per `infra/runbooks/background-jobs-cutover.md`.
- [ ] **17.4 · Build, push, deploy, and smoke-verify**. Build and push pinned Git revision images to ECR, start all 7 ECS Fargate services (`frontend`, `property-service`, `engagement-service`, `agent-api`, `agent-dispatcher`, `agent-worker`, `rabbitmq`) with `ESTATEFLOW_EXECUTION_SCOPE=hosted`, write the release runbook in `infra/runbooks/`, and verify sign-in, photo upload, publication, search, and seller answer delivery from the hosted URL.

## Architecture and service placement

| Component | AWS Target | Networking & Storage |
| --- | --- | --- |
| `frontend` | ECS Fargate service (`estateflow-frontend` ECR image) | Receives HTTP `:3000` from ALB behind CloudFront HTTPS; calls backend services via ECS Service Connect (`http://property-service:8000`, `http://engagement-service:8000`, `http://agent-api:8000`). |
| `property-service` | ECS Fargate service (`estateflow-property` ECR image) | Private SG (`:8000`); direct VPC TLS (`verify-full`) to `estateflow-postgres-dev` (`estateflow_property` role); IAM Task Role scoped to `estateflow-dev-photos-bigbug-mumbai`. |
| `engagement-service` | ECS Fargate service (`estateflow-engagement` ECR image) | Private SG (`:8000`); direct VPC TLS (`verify-full`) to `estateflow-postgres-dev` (`estateflow_engagement` role); calls `property-service` via Service Connect. |
| `agent-api` | ECS Fargate service (`estateflow-agent` ECR image) | Private SG (`:8000`); `ESTATEFLOW_EXECUTION_SCOPE=hosted`; direct VPC TLS to RDS (`estateflow_agent` role) + outbound HTTPS to Anthropic API. |
| `agent-dispatcher` | ECS Fargate service (`estateflow-agent` ECR image) | `ESTATEFLOW_EXECUTION_SCOPE=hosted`; polls `agent.dispatches` in RDS and publishes to `rabbitmq` via Service Connect. |
| `agent-worker` | ECS Fargate service (`estateflow-agent` ECR image) | `ESTATEFLOW_EXECUTION_SCOPE=hosted`; Celery worker consuming `estateflow.jobs.hosted` from `rabbitmq`; IAM Task Role scoped to S3 photo reads + outbound HTTPS to Anthropic API. |
| `rabbitmq` | ECS Fargate service (`rabbitmq:4.4.1`) | Private SG (`:5672`); mounts Amazon EFS volume at `/var/lib/rabbitmq` for persistent queue/broker state. |

## Decisions

- **Hosting target (2026-11-29):** Selected **Amazon ECS on Fargate** (7 isolated ECS services in 1 cluster with ECS Service Connect, ECR, ALB + CloudFront TLS, EFS for `rabbitmq-data`, and AWS Secrets Manager) over raw EC2 VMs to provide true per-service isolation, least-privilege IAM Task Roles, and serverless container orchestration within the remaining AWS credits.
- **Public subnet placement:** Run Fargate tasks in the default VPC public subnets with `assignPublicIp: ENABLED` and strict Security Groups (zero public inbound on backend/broker SGs) to avoid NAT Gateway hourly/data charges while still allowing outbound calls to ECR, Secrets Manager, S3, Cognito, and the Anthropic API.
- **HTTPS termination:** Place Amazon CloudFront in front of the ALB to provide an `https://*.cloudfront.net` endpoint for Cognito OAuth callbacks and Auth.js cookies without requiring a custom domain. Set `AUTH_TRUST_HOST=true` and `AUTH_URL` to the CloudFront origin.

## Phase acceptance

1. The release runbook in `infra/runbooks/` reproduces the build, ECR push, migration, cutover, and ECS deployment from a pinned Git revision.
2. Zero local `agent.jobs` remain active (`queued`, `running`, or `retry_wait`) on any local scope at cutover, and `ESTATEFLOW_EXECUTION_SCOPE=hosted` is active across `agent-api`, `agent-dispatcher`, and `agent-worker`.
3. From the hosted CloudFront HTTPS URL, verify Cognito buyer/seller sign-in, S3 photo upload, listing publication, structured/AI search, Property Chat, and seller answer delivery to the buyer's conversation.
