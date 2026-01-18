FROM python:3.11-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY a2a_server.py debate_agent.py A2A_INTEGRATION.md ./

EXPOSE 8000
CMD ["python", "a2a_server.py"]

