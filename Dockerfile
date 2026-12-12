# Container image for hosts that run Docker (section 18). Not used for local development.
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

# Shell form so the host's $PORT is expanded at start-up.
CMD streamlit run app.py --server.port=${PORT} --server.address=0.0.0.0 --server.headless=true
