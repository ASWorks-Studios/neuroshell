FROM python:3.12-slim AS builder
WORKDIR /src
RUN apt-get update && apt-get install -y --no-install-recommends g++ && rm -rf /var/lib/apt/lists/*
COPY . .
RUN python -m pip wheel --no-cache-dir --wheel-dir /wheels '.[native]'

FROM python:3.12-slim AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 libgomp1 git ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=builder /wheels /wheels
RUN python -m pip install --no-cache-dir --no-index --find-links=/wheels 'neuroshell[native]' && rm -rf /wheels
RUN groupadd --system neuroshell && useradd --system --gid neuroshell --home-dir /home/neuroshell --create-home neuroshell && mkdir /data && chown neuroshell:neuroshell /data
ENV NEUROSHELL_DATA_DIR=/data PYTHONUNBUFFERED=1 TERM=xterm-256color
ENV NEUROSHELL_MODEL_DIR=/models/native_ai
WORKDIR /home/neuroshell
USER neuroshell
# Mount a verified model bundle read-only at /models/native_ai.
# The browser terminal is retired; no HTTP listener is part of this image.
ENTRYPOINT ["neuroshell"]
