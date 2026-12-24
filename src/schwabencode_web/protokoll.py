# SPDX-License-Identifier: EUPL-1.2
"""Die Protokollzeile, wie sie auf stdout geht: erst gebaut, dann geschwärzt.

Jede Zeile, auch der Stacktrace von `logger.exception`, läuft durch die eine Schwärzung des
Kerns (A1696). So hängt kein Geheimnis daran, dass jede Stelle im Code an `schwaerzen` denkt.
Bekannte Werte kennt der Formatter nicht, denn der Klartext wird nirgends abgelegt (01 §8):
geschwärzt werden die Muster (Schlüsselblöcke, Kopfzeilen, Adressen mit Zugang, Token-Formen).
"""

import logging

from schwabencode_kern.pruefungen.geheimnisse import schwaerzen


class SchwaerzendeZeile(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return schwaerzen(super().format(record))
