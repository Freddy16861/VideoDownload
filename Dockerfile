FROM python:3.12-slim

# Install system dependencies including FFmpeg
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    nodejs \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python requirements
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source code
COPY app/ app/

ENV HOST=0.0.0.0
ENV PORT=8000
ENV FREDDEAZY_DATA_DIR=/data

VOLUME ["/data"]

EXPOSE 8000

CMD ["python", "-m", "app.launcher", "--mode", "server"]
