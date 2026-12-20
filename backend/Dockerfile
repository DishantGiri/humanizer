FROM python:3.12-slim

# Prevent Python from writing bytecode and enable unbuffered output for real-time logging
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

ENV FASTEMBED_CACHE_PATH=/app/.embeddings
COPY similarity.py .
RUN python similarity.py

# Pre-download NLTK corpora (WordNet, OMW, punkt_tab, cmudict) into /app/nltk_data
ENV NLTK_DATA=/app/nltk_data
RUN python -m nltk.downloader -d /app/nltk_data wordnet omw-1.4 punkt_tab cmudict

# Copy application files
COPY . .

# Create non-root user for container security
RUN useradd -m appuser && chown -R appuser:appuser /app && chmod -R go-w /app/nltk_data
USER appuser

EXPOSE 8000

# Container healthcheck using FastAPI health endpoint
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD curl -f http://localhost:${PORT}/api/health || exit 1

CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT}"]
