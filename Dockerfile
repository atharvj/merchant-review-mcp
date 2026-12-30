FROM python:3.12.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    MCP_BROWSER_HEADLESS=1 MCP_BIND_HOST=0.0.0.0 PORT=8080 REVIEW_STATE_DIR=/state
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m playwright install --with-deps chromium --only-shell \
    && apt-get update && apt-get install -y --no-install-recommends tini tesseract-ocr tesseract-ocr-eng fonts-liberation \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home -u 10001 reviewer \
    && install -d -m 700 -o reviewer /state /app/screenshots \
    && mkdir /app/approved_review_images && touch invocations.log && chown reviewer invocations.log
COPY . .
USER reviewer
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=4s --start-period=10s CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/readyz',timeout=3)"
ENTRYPOINT ["/usr/bin/tini","--","python","-m","review_api"]
CMD ["--fixtures","--master","--website","--pricing","--reviews"]
