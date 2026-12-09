FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 WEB_HOST=0.0.0.0 WEB_DB_PATH=/workspace-data/workspace.sqlite3
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --system --uid 10001 studio \
    && install -d -o studio -g studio /workspace-data
COPY agents agents
COPY prompts prompts
COPY web web
USER studio
EXPOSE 8080
CMD ["python", "-m", "web.server"]
