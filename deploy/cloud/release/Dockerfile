FROM node:24-trixie-slim@sha256:fc3d17e5f2086c620cceb5410af6a7b1e44e6e3079865fbd991101784c896fe6 AS node
FROM python:3.11-slim-trixie@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d
COPY --from=node /usr/local/bin/node /usr/local/bin/
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && \
    apt-get update && apt-get install -y --no-install-recommends ca-certificates git && rm -rf /var/lib/apt/lists/* && \
    npm install -g @railway/cli@5.45.0 wrangler@4.177.0 --no-audit --no-fund && railway --version && wrangler --version
WORKDIR /opt/naiwa
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt -r requirements-publisher.txt
COPY . .
COPY . /opt/release-source/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["python","-I","-u","/opt/naiwa/ship.py"]
