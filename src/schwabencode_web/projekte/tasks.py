# SPDX-License-Identifier: EUPL-1.2
"""Jobs der App `projekte` in der Warteschlange `standard` (01 §4, 13 §1).

- `einrichten(lauf_id)`: „Projekt einrichten“ (04 §8, A455). Eingereiht von
  `einrichtung.einrichtung_starten` mit `lock` und `queueing_lock` = `projekt-einrichten-<id>`:
  je Projekt höchstens einer wartend und einer laufend. Hängende Jobs holt B5 zurück.
"""

from procrastinate.contrib.django import app

from schwabencode_web.projekte import einrichtung

WARTESCHLANGE = "standard"


@app.task(name="projekte.einrichten", queue=WARTESCHLANGE)
def einrichten(lauf_id: int) -> None:
    einrichtung.lauf_ausfuehren(lauf_id)
