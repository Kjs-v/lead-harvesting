FROM python:3.12-slim

RUN useradd --create-home --uid 10001 agent
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY kjs_agent ./kjs_agent

USER agent
VOLUME ["/data"]
ENV AGENT_STORE_PATH=/data/agent_state.db PYTHONUNBUFFERED=1
CMD ["python", "-m", "kjs_agent", "serve"]
