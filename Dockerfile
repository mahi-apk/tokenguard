FROM python:3.14-slim

RUN pip install --no-cache-dir pytest trio markupsafe

RUN useradd --create-home --uid 10001 runner

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONIOENCODING=utf-8
ENV PYTHONPATH=/workspace/src

WORKDIR /workspace

USER runner

ENTRYPOINT ["python"]
