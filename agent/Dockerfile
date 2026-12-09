FROM python:3.12-slim

RUN useradd --create-home --uid 10001 agent
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Optional headless browser for JavaScript websites. Build with WITH_BROWSER=1 (adds about 300 MB to the image).
ARG WITH_BROWSER=0
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
COPY requirements-browser.txt .
RUN if [ "$WITH_BROWSER" = "1" ]; then       pip install --no-cache-dir -r requirements-browser.txt &&       playwright install --with-deps --only-shell chromium &&       chmod -R a+rX /ms-playwright && rm -rf /var/lib/apt/lists/*;     fi
COPY kjs_agent ./kjs_agent
# /data must belong to the agent user, or SQLite can't create its state file there.
RUN mkdir -p /data && chown agent:agent /data

USER agent
VOLUME ["/data"]
ENV AGENT_STORE_PATH=/data/agent_state.db PYTHONUNBUFFERED=1
CMD ["python", "-m", "kjs_agent", "serve"]
