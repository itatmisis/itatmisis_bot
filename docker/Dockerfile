FROM node:22.23.3-alpine3.24@sha256:0a7108bf6c7bf5de370ffb1a3ed6be93d405b43ff159f681a8d18c0e2bc2e402 AS frontend-build

ARG VITE_BASE_PATH=/app/
ARG VITE_API_BASE_URL=
ARG VITE_APP_VERSION=unknown
ENV VITE_BASE_PATH=$VITE_BASE_PATH
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL
ENV VITE_APP_VERSION=$VITE_APP_VERSION

WORKDIR /frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

FROM python:3.12.15-alpine3.24@sha256:1b668429b3511ab407d8e00648891631b0b1a4d7e15e3ca70f38ab5b91ad4ab4

ARG RELEASE_COMMIT=unknown
LABEL org.opencontainers.image.revision=$RELEASE_COMMIT
ENV RELEASE_COMMIT=$RELEASE_COMMIT
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /code

RUN apk upgrade --no-cache \
    && apk add --no-cache libzbar

COPY requirements/base.txt requirements/base.txt
COPY requirements/production.txt requirements/production.txt
COPY requirements/production-constraints.txt requirements/production-constraints.txt

RUN pip3 install --no-cache-dir \
        pip==26.2.1 setuptools==84.0.0 wheel==0.48.0 \
    && pip3 install --no-cache-dir -c requirements/production-constraints.txt -r requirements/production.txt

# Package installers and their vendored networking/parsing code are build tools.
# The runtime uses only the installed application dependencies.
RUN pip3 uninstall --yes pip setuptools wheel

COPY src /code/src
COPY translations /code/translations
COPY scripts /code/scripts
COPY alembic.ini /code/alembic.ini
COPY postgres/alembic /code/postgres/alembic
COPY postgres/migrations /code/postgres/migrations
COPY --from=frontend-build /frontend/dist /code/frontend/dist

RUN addgroup -S -g 10001 itam \
    && adduser -S -D -H -u 10001 -G itam itam \
    && mkdir -p /data/logs /data/uploads /data/academic-credit \
    && chown -R itam:itam /data \
    && chmod -R a+rX,go-w /code

USER 10001:10001
