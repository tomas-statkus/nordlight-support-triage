# The embedding service for Azure (Part L): Ollama on CPU with only bge-m3, baked in so a cold start
# never downloads the model.
#
#   docker build -f embed/Dockerfile --build-arg BGE_M3_DIGEST=<digest> -t nordlight-embed embed/
#
# The digest is the one eval/baselines.json pins for retrieval (the workflows read it from there): the
# build fails if the registry now serves a different bge-m3, because the evaluation numbers are only
# valid for that exact model.
#
# The stock ollama/ollama image is ~4.9 GB, ~4.4 GB of it GPU libraries (cuda_v12, cuda_v13,
# mlx_cuda_v13, vulkan) that a Container Apps CPU replica never loads. The final stage keeps only the
# binary, the top-level CPU libraries and llama-server (~75 MB) on the same Ubuntu 24.04 base, so the
# glibc and libstdc++ they were built against are the ones present. embed-check.yml runs ldd on all of
# them and fails on any missing library.

ARG OLLAMA_VERSION=0.40.21

FROM ollama/ollama:${OLLAMA_VERSION} AS fetch
ARG BGE_M3_DIGEST
RUN test -n "$BGE_M3_DIGEST" || { echo "BGE_M3_DIGEST build arg is required" >&2; exit 1; }
ENV OLLAMA_MODELS=/models
# curl only in this stage. The digest is the one Ollama's /api/tags reports (what eval/gate.py and
# embed-check compare), not the sha256 of the manifest file: those differ for the same model.
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*
RUN set -eu; \
    ollama serve > /tmp/serve.log 2>&1 & \
    for _ in $(seq 60); do curl -sf http://127.0.0.1:11434/api/tags > /dev/null && break; sleep 1; done; \
    ollama pull bge-m3; \
    got="$(curl -sf http://127.0.0.1:11434/api/tags | grep -o '"digest":"[0-9a-f]*"' | cut -d'"' -f4)"; \
    if [ "$got" != "$BGE_M3_DIGEST" ]; then \
        echo "bge-m3 digest is $got, expected $BGE_M3_DIGEST (eval/baselines.json)" >&2; exit 1; \
    fi; \
    echo "bge-m3 digest $got matches"
# Top-level files and symlinks only (cp -a keeps the .so symlink chain); no GPU subdirectories.
RUN mkdir -p /stage/usr/lib/ollama \
    && find /usr/lib/ollama -maxdepth 1 \( -type f -o -type l \) -exec cp -a {} /stage/usr/lib/ollama/ \;

FROM ubuntu:24.04
RUN useradd --system --uid 10002 --create-home --home-dir /home/ollama ollama
COPY --from=fetch /usr/bin/ollama /usr/bin/ollama
COPY --from=fetch /stage/usr/lib/ollama/ /usr/lib/ollama/
COPY --from=fetch --chown=ollama:ollama /models /models
ENV OLLAMA_HOST=0.0.0.0:11434 \
    OLLAMA_MODELS=/models \
    OLLAMA_KEEP_ALIVE=-1 \
    OLLAMA_MAX_LOADED_MODELS=1 \
    OLLAMA_NUM_PARALLEL=1 \
    OLLAMA_NOPRUNE=1
USER ollama
EXPOSE 11434
ENTRYPOINT ["/usr/bin/ollama"]
CMD ["serve"]
