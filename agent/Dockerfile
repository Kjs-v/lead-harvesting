FROM python:3.12-slim

RUN useradd --create-home --uid 10001 agent
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY kjs_agent ./kjs_agent
# /data must belong to the agent user, or SQLite can't create its state file there.
RUN mkdir -p /data && chown agent:agent /data

USER agent
VOLUME ["/data"]
ENV AGENT_STORE_PATH=/data/agent_state.db PYTHONUNBUFFERED=1
CMD ["python", "-m", "kjs_agent", "serve"]
