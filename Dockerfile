# Python slim image
FROM python:3.11-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py config.example.yaml README.md .

# Data dir
RUN mkdir -p /app/data

ENV PYTHONUNBUFFERED=1

CMD ["python", "bot.py"]
