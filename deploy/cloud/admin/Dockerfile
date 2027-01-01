FROM cloudflare/cloudflared:latest@sha256:1984c699f48667554b8249e4f4953bf3d217ec20a9f6974a3770fb79712087e4 AS tunnel
FROM restic/restic:0.18.1@sha256:39d9072fb5651c80d75c7a811612eb60b4c06b32ffe87c2e9f3c7222e1797e76 AS backup
FROM python:3.11-slim-trixie@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d
WORKDIR /srv/backend
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 NAIWA_PRODUCTION=1 NAIWA_STORAGE=/data/gallery HOME=/tmp \
    NAIWA_DB_SSLROOTCERT=/srv/backend/deploy/prod-ca-2021.crt NAIWA_DB_SSLMODE=verify-full NAIWA_DB_NAME=postgres NAIWA_DB_PORT=5432 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client-17 ca-certificates util-linux && rm -rf /var/lib/apt/lists/*
COPY --from=tunnel /usr/local/bin/cloudflared /usr/local/bin/cloudflared
COPY --from=backup /usr/bin/restic /usr/local/bin/restic
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements-access.txt -r requirements-publisher.txt
COPY . .
RUN if [ -e deploy/release-commit.txt ]; then chmod 0444 deploy/release-commit.txt; fi
RUN python -c "import admin.access, scripts.publish_r2, boto3, jwt" && restic version && cloudflared version && pg_dump --version
CMD ["sh", "launch.sh"]
