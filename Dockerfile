# ==============================================================================
# Stage 1: Build NestJS backend + prune devDependencies (Debian glibc)
# ==============================================================================
FROM node:22-bookworm-slim AS builder

WORKDIR /app/backend

COPY backend/package.json backend/package-lock.json ./
RUN npm ci

COPY backend/ ./
RUN npm run build && npm prune --omit=dev

# ==============================================================================
# Stage 2: Production Runtime (Node.js 22 + Python 3 venv + /pipeline)
# ==============================================================================
FROM node:22-bookworm-slim AS runtime

ENV NODE_ENV=production \
    PORT=3000 \
    API_PREFIX=api/v1 \
    TRUST_PROXY=1 \
    GOOGLE_CLIENT_ID=150067827227-5ea7bl8j5rbgckq87q19bqrduvbct35l.apps.googleusercontent.com \
    PYTHON_BIN=/opt/venv/bin/python \
    PIPELINE_SCRIPT_PATH=/app/pipeline/run_pipeline.py \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 \
      python3-venv \
      python3-pip \
      ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python pipeline dependencies in an isolated venv (avoids Debian PEP 668 error)
COPY pipeline/requirements.txt /app/pipeline/requirements.txt
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir -r /app/pipeline/requirements.txt

# Copy Python pipeline scripts and compiled NestJS backend
COPY pipeline/ /app/pipeline/
COPY --from=builder /app/backend/package.json /app/backend/package.json
COPY --from=builder /app/backend/node_modules /app/backend/node_modules
COPY --from=builder /app/backend/dist /app/backend/dist

# Ensure non-root node user can write pipeline/backup_data if needed
RUN mkdir -p /app/pipeline/backup_data \
    && chown -R node:node /app

USER node
WORKDIR /app/backend

EXPOSE 3000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD node -e "const p=process.env.PORT||3000; fetch('http://127.0.0.1:'+p+'/api/v1/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"

CMD ["node", "dist/main"]
