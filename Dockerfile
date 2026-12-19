# syntax=docker/dockerfile:1.7
#
# SynthDataGen image: the tool, its web app, and the Microsoft ODBC driver, with the locked safety
# settings and any shipped projects (with their approved text pools) baked in.
#
# Build it with scripts/release.ps1. By hand:
#   docker build -t synthgen:dev --build-arg IMAGE_VERSION=dev .
#   docker build -t synthgen:1.0 --build-arg IMAGE_VERSION=1.0 \
#       --build-context safety=D:\controlled\safety --build-context projects=D:\controlled\projects .
#
# Nothing secret goes in the image: no credentials, no tokens, no real data. Sign-in to Azure
# happens at run time (device code), and the AI provider keys, if you build pools, come from the
# environment of whoever runs `pool build`.

ARG PYTHON_IMAGE=python:3.14-slim-bookworm

# --- the locked safety settings (replace with --build-context safety=<folder>) -------------------
FROM scratch AS safety
COPY src/synthgen/safety_defaults/ /

# --- projects shipped with this image (replace with --build-context projects=<folder>) -----------
FROM scratch AS projects
COPY examples/ /

# --- extra CA certificates (replace with --build-context certs=<folder of .crt files>) -----------
# On a network that re-signs HTTPS traffic (a firewall that inspects TLS), the build cannot download
# packages until it trusts that network's root certificate. Put the PEM .crt files (public
# certificates, not keys) in a folder and pass it. Default: none.
FROM scratch AS certs
COPY docker/certs/README.txt /README.txt

# --- build the package into a virtual environment ------------------------------------------------
FROM ${PYTHON_IMAGE} AS build
COPY --from=certs / /usr/local/share/ca-certificates/extra/
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential unixodbc-dev ca-certificates \
    && update-ca-certificates \
    && rm -rf /var/lib/apt/lists/*
# pip ships its own certificate list; point it at the system one (which now includes the extras)
ENV PIP_CERT=/etc/ssl/certs/ca-certificates.crt
WORKDIR /src
COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir ".[sqlserver,excel,ui]" "urllib3>=2.8.0" \
    && /opt/venv/bin/pip uninstall -y pip
# "urllib3>=2.8.0" raises a library that arrives indirectly (through the Azure packages) to a version
# with known security fixes, which the release scan (Trivy) requires; raise the number here when a
# later scan names another. pip is removed because nothing needs it at run time, and it carries its
# own bundled copies of libraries (urllib3, msgpack, setuptools) that the scan would also flag.

# --- the runtime image ---------------------------------------------------------------------------
FROM ${PYTHON_IMAGE}
ARG IMAGE_VERSION=dev

# Trust the same extra certificates at run time (sign-in to Azure goes through the same network)
COPY --from=certs / /usr/local/share/ca-certificates/extra/

# Microsoft ODBC Driver 18 for SQL Server. ACCEPT_EULA=Y accepts Microsoft's licence terms for the
# driver; the image owner should have confirmed those terms are acceptable (see docs/docker.md).
# libgssapi-krb5-2 is installed by name because the driver needs it but its package does not declare
# it: left to arrive as a dependency of curl, the purge below removed it and the driver could not load.
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends curl gnupg ca-certificates unixodbc libgssapi-krb5-2 \
    && update-ca-certificates \
    && curl -fsSL https://packages.microsoft.com/keys/microsoft.asc \
        | gpg --dearmor -o /usr/share/keyrings/microsoft-prod.gpg \
    && echo "deb [arch=amd64,arm64 signed-by=/usr/share/keyrings/microsoft-prod.gpg] https://packages.microsoft.com/debian/12/prod bookworm main" \
        > /etc/apt/sources.list.d/mssql-release.list \
    && apt-get update \
    && ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql18 \
    && apt-get purge -y --auto-remove curl gnupg \
    && rm -rf /var/lib/apt/lists/*

# The base image's own pip is not needed at run time and carries bundled copies of libraries
# (urllib3, msgpack, setuptools) that a vulnerability scan flags; the app runs from /opt/venv.
RUN /usr/local/bin/python -m pip uninstall -y pip

COPY --from=build /opt/venv /opt/venv
# Owned by root and read-only to the app user: analysts cannot change the safety settings or the
# shipped projects from inside the container.
COPY --from=safety / /opt/synthgen/safety
COPY --from=projects / /opt/synthgen/projects

RUN useradd --create-home --uid 10001 synth \
    && mkdir /workspace && chown synth:synth /workspace

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    SYNTHGEN_WORKSPACE=/workspace \
    SYNTHGEN_SAFETY_DIR=/opt/synthgen/safety \
    SYNTHGEN_SEED_PROJECTS=/opt/synthgen/projects \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    SYNTHGEN_IN_DOCKER=1 \
    SYNTHGEN_IMAGE_VERSION=${IMAGE_VERSION}

LABEL org.opencontainers.image.title="SynthDataGen" \
      org.opencontainers.image.version="${IMAGE_VERSION}" \
      org.opencontainers.image.description="Synthetic test-data generator (fictional data only)"

USER synth
WORKDIR /workspace
# Publish this only to localhost:  docker run -p 127.0.0.1:8765:8765 ...
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8765/api/session', timeout=3)"

ENTRYPOINT ["synthgen"]
CMD ["ui", "--host", "0.0.0.0", "--workspace", "/workspace"]
