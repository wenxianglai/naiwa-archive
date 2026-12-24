FROM python:3.11-slim
WORKDIR /srv
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY app/ app/
USER 65534:65534
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.mock:create_mock_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
