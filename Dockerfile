FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PORT=8000
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Pre-train the model at build time so the first request is fast.
RUN python -c "import app"
EXPOSE 8000
# 1 worker: the LBPH model lives in memory, so all requests must share it.
CMD ["sh", "-c", "gunicorn -b 0.0.0.0:${PORT} -w 1 --threads 4 --timeout 120 app:app"]
