# SPDX-License-Identifier: EUPL-1.2
# Abbild von Schwabencode in zwei Stufen (docs/spec/01-architektur.md Abschnitt 5, 12 Abschnitt 2):
#   betrieb      Laufzeitpakete und Quelltext, für web und worker
#   entwicklung  zusätzlich Prüfwerkzeuge, php-cli mit SQLite (Korpus) und postgresql-client
# Systemprogramme im Abbild: nur git und openssh-client (Betrieb), dazu die der Entwicklungsstufe.
# Pakete werden ausschließlich mit --require-hashes aus den Lockdateien installiert.

FROM python:3.13-slim AS basis

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src

RUN apt-get update \
    && apt-get install -y --no-install-recommends git openssh-client \
    && rm -rf /var/lib/apt/lists/*

# Nutzer ohne Root. Kennung 1000, damit eingehängte Repo-Ordner auf einem Entwicklungsrechner
# mit der üblichen ersten Nutzerkennung beschreibbar bleiben.
RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin schwabencode \
    && mkdir -p /app /var/lib/schwabencode \
    && chown schwabencode:schwabencode /app /var/lib/schwabencode

WORKDIR /app

COPY requirements/basis.txt requirements/basis.txt
RUN pip install --require-hashes --no-deps -r requirements/basis.txt
RUN printf '#!/bin/sh\nexec python -m schwabencode_kern.cli "$@"\n' > /usr/local/bin/schwabencode && chmod 755 /usr/local/bin/schwabencode


FROM basis AS betrieb

COPY --chown=schwabencode:schwabencode src src
USER schwabencode
EXPOSE 8000
# Der Einstiegspunkt `python -m schwabencode_web <web|worker>` entsteht mit Baustufe B3.
CMD ["python", "-m", "schwabencode_web", "web"]


FROM basis AS entwicklung

RUN apt-get update \
    && apt-get install -y --no-install-recommends php-cli php-sqlite3 postgresql-client \
    && rm -rf /var/lib/apt/lists/*

COPY requirements/dev.txt requirements/dev.txt
RUN pip install --require-hashes --no-deps -r requirements/dev.txt

USER schwabencode
# Das Repo wird im Betrieb dieser Stufe eingehängt (compose.test.yml), nicht hineinkopiert.
CMD ["bash"]
