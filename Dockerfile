# Container image for hosts that run Docker (section 18): Render, Railway, Hugging Face Spaces.
# Not used for local development. The app listens on $PORT, which the host sets.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8501

WORKDIR /app

# Install dependencies first so code changes do not invalidate this layer.
COPY requirements.txt pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Run as an ordinary user (uid 1000, which Hugging Face Spaces expects) who can write the
# brief files and the Adzuna cache.
RUN useradd --create-home --uid 1000 scout && chown -R scout /app
USER scout

EXPOSE 8501

# Shell form so the host's $PORT is expanded at start-up.
CMD streamlit run app.py --server.port=${PORT} --server.address=0.0.0.0 --server.headless=true
