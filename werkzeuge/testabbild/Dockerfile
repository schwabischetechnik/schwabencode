# SPDX-License-Identifier: EUPL-1.2
# Testabbild für die Sandbox (docs/spec/12 Abschnitt 3): Python, pytest, ruff, git und die
# GNU-Werkzeuge, die 05 Abschnitt 9 von einem Sandbox-Abbild verlangt (coreutils mit `timeout`
# und `realpath`, GNU grep, sh, cat). NUR FÜR DIE TESTUMGEBUNG, gebaut ohne Register als
# `sc-test-python:lokal` von werkzeuge/testumgebung.sh:
#   docker build -t sc-test-python:lokal werkzeuge/testabbild
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

COPY anforderungen.txt /tmp/anforderungen.txt
RUN pip install --require-hashes --no-deps -r /tmp/anforderungen.txt \
    && rm /tmp/anforderungen.txt

WORKDIR /arbeit
