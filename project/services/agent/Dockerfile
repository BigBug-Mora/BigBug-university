FROM python:3.14.6-slim-bookworm
WORKDIR /app
COPY shared/requirements-auth.txt project/shared/
COPY services/agent/requirements.txt project/services/agent/
RUN python -m pip install --no-cache-dir -r project/services/agent/requirements.txt
COPY shared/cognito.py shared/service_auth.py shared/inspection_context.py shared/showcase_context.py shared/seller_chat.py shared/seller_proposals.py shared/search_contract.py shared/chat_evidence.py project/shared/
COPY shared/inquiries.py shared/inquiry_answers.py project/shared/
COPY services/agent/*.py project/services/agent/
USER 10001:10001
CMD ["python", "-m", "uvicorn", "project.services.agent.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
