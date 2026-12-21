# QueryMind CLI in a container. Read-only by design, so mount nothing you would not
# let the tool read.
#   docker build -t querymind .
#   docker run --rm -e QUERYMIND_DB_URL=sqlite:///data/shop.db -v "$PWD/demo:/data:ro" querymind ask "how many orders?"
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Copy only what the build needs, so a code change does not invalidate the dep layer.
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install . && rm -rf /tmp/*

# Non-root, no home directory writes outside the config dir.
RUN useradd --create-home --uid 10001 querymind \
    && mkdir -p /work \
    && chown querymind:querymind /work
USER querymind
WORKDIR /work

ENTRYPOINT ["querymind"]
CMD ["--help"]
