FROM python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir output && chown nobody output
COPY main.py provider.py source.py sync.py evaluate.py ./
USER nobody
ENTRYPOINT ["python", "main.py"]
