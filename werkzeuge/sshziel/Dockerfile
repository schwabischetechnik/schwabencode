# SPDX-License-Identifier: EUPL-1.2
# Ziel für Dev-SSH, Sandbox, Integration und Live in den Tests (docs/spec/12 Abschnitt 3).
# NUR FÜR DIE TESTUMGEBUNG. Der Schlüssel liegt nicht im Abbild, sondern kommt beim Start aus
# dem Volumen /schluessel (erzeugt von werkzeuge/testschluessel.sh).
FROM python:3.13-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends openssh-server bash git coreutils docker-cli \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /run/sshd \
    && useradd --create-home --shell /bin/bash ziel \
    && passwd -l ziel

COPY einstieg.sh /usr/local/bin/einstieg.sh
RUN chmod 0755 /usr/local/bin/einstieg.sh

EXPOSE 22
ENTRYPOINT ["/usr/local/bin/einstieg.sh"]
