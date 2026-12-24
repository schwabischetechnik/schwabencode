# SPDX-License-Identifier: EUPL-1.2
# Befehle von Schwabencode (docs/spec/12-tests-und-abnahme.md Abschnitt 2).
# Alle Ziele laufen in Containern, damit der Rechner außer Docker (und make) nichts braucht.

TEST = docker compose -f compose.test.yml
ENTW = $(TEST) run --rm entwicklung

.PHONY: abbild pruefen e2e abnahme sperren vorfuehrung

abbild:
	docker build --target betrieb -t schwabencode:lokal .
	docker build --target entwicklung -t schwabencode:entwicklung .

pruefen:
	$(TEST) up -d --wait db
	$(ENTW) sh -c 'ruff check . \
		&& ruff format --check . \
		&& mypy --strict src/schwabencode_kern \
		&& mypy src/schwabencode_web \
		&& pytest -m "not e2e" --cov --cov-report=json:coverage.json -q \
		&& python werkzeuge/abdeckung.py coverage.json'

# Bereitet die Testumgebung vor, führt die Ende-zu-Ende-Tests aus und fährt die Dienste herunter.
# Der Exit-Code ist der von pytest (auch "keine Tests gefunden" ist kein Erfolg).
e2e:
	bash werkzeuge/testumgebung.sh hoch
	$(ENTW) pytest -m e2e; code=$$?; bash werkzeuge/testumgebung.sh runter; exit $$code

# Der Ordner für die Belege kommt aus der Umgebungsvariablen BELEGORDNER (siehe werkzeuge/abnahme.sh).
abnahme:
	bash werkzeuge/abnahme.sh "$(STUFE)"

sperren:
	docker run --rm -u "$$(id -u):$$(id -g)" -e HOME=/tmp -v "$$PWD":/w -w /w python:3.13-slim sh -c \
		'pip install -q --user pip-tools && export PATH="$$PATH:/tmp/.local/bin" \
		&& pip-compile -q --generate-hashes --allow-unsafe --strip-extras -o requirements/basis.txt requirements/basis.in \
		&& pip-compile -q --generate-hashes --allow-unsafe --strip-extras -o requirements/dev.txt requirements/dev.in'

# 12 §3: compose.yml mit SC_SCHEIN_KI=1 zusammen mit den Testdiensten; kehrt zurück, wenn /gesund
# 200 meldet. Die Anmeldung an der Vorführung über das Test-Forgejo folgt (A1688).
vorfuehrung:
	bash werkzeuge/testumgebung.sh hoch
	SC_SCHEIN_KI=1 bash werkzeuge/vorfuehrung.sh compose.yml
	@echo "Testnutzer im Test-Forgejo: anna (Leitung), bert (Schreibrecht), lea (Leserecht)."
