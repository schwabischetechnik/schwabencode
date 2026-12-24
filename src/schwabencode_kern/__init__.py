# SPDX-License-Identifier: EUPL-1.2
"""Schwabencode, der Kern ohne Django."""

# Die eine Versionsangabe zur Laufzeit. Das Abbild installiert den Quellbaum, nicht das Paket
# (A423): `importlib.metadata` kennt sie dort nicht. Ein Test hält sie gleich mit pyproject.toml.
VERSION = "1.1.0"
