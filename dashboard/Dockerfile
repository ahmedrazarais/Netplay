# =============================================================================
# NetPlay dashboard: FastAPI backend + one static HTML/JS page.
# It runs our bash/python scripts, so it needs bash, curl and the docker CLI.
# =============================================================================

# Grab ONLY the docker command-line binary from the official docker CLI image.
FROM docker:27.3.1-cli AS dockercli

# Main image: official slim Python 3.12.
FROM python:3.12-slim

# curl is used by the bash scripts (test_all.sh etc.).
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/*

# Copy the docker CLI (talks to the host's Docker through the mounted socket).
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker

WORKDIR /app

# Install Python dependencies first (better Docker layer caching).
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# The application code and the single-page frontend.
COPY app.py .
COPY static ./static

EXPOSE 8080

# uvicorn = ASGI web server that runs the FastAPI app on port 8080.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
