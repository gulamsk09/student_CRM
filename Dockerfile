FROM python:3.11-slim

WORKDIR /app

# Pillow / QR code aur build dependencies ke liye
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Streamlit config directory taaki secrets mount ho sakein
RUN mkdir -p /app/.streamlit

ENV APP_FILE=app.py
