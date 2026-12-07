FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-psycopg2 python3-boto3 chromium ca-certificates fonts-liberation && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY probe.py bench.py persistence_qa.py test_persistence_qa.py /app/
RUN python3 -m unittest -v test_persistence_qa
RUN useradd --create-home --uid 10001 appuser
USER appuser
ENV PYTHONUNBUFFERED=1 PORT=10000
EXPOSE 10000
CMD ["python3","/app/probe.py"]
