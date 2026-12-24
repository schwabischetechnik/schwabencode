"""Kleine Fabrik für gültige Zeilen in den Modelltests. Jeder Aufruf legt eine neue Zeile an."""

from itertools import count
from typing import Any

from schwabencode_web.aufgaben.models import Aufgabe, Epic, Schrittlauf
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte.models import Projekt, Verbindung

_nr = count(1)


def nutzer(username: str | None = None, **werte: Any) -> Nutzer:
    n = next(_nr)
    werte.setdefault("forgejo_id", 1000 + n)
    werte.setdefault("anzeigename", username or f"nutzer{n}")
    return Nutzer.objects.create_user(username=username or f"nutzer{n}", **werte)


def verbindung(art: str, **werte: Any) -> Verbindung:
    werte.setdefault("name", f"{art}-{next(_nr)}")
    werte.setdefault("einstellungen", {})
    werte.setdefault("geheimnisse", b"verschluesselt")
    return Verbindung.objects.create(art=art, **werte)


def projekt(**werte: Any) -> Projekt:
    n = next(_nr)
    werte.setdefault("name", f"Projekt {n}")
    werte.setdefault("kurz", f"p{n}")
    werte.setdefault("repo_besitzer", "werkstatt")
    werte.setdefault("repo_name", f"repo{n}")
    if "forgejo" not in werte:
        werte["forgejo"] = verbindung("forgejo")
    if "sandbox" not in werte:
        werte["sandbox"] = verbindung("ssh")
    return Projekt.objects.create(**werte)


def epic(**werte: Any) -> Epic:
    if "projekt" not in werte:
        werte["projekt"] = projekt()
    werte.setdefault("titel", "Epic")
    return Epic.objects.create(**werte)


def aufgabe(**werte: Any) -> Aufgabe:
    if "projekt" not in werte:
        werte["projekt"] = projekt()
    if "angelegt_von" not in werte:
        werte["angelegt_von"] = nutzer()
    werte.setdefault("kette", "haupt")
    werte.setdefault("schritt", "chat")
    return Aufgabe.objects.create(**werte)


def lauf(**werte: Any) -> Schrittlauf:
    if "aufgabe" not in werte:
        werte["aufgabe"] = aufgabe()
    werte.setdefault("schritt", "chat")
    werte.setdefault("runde", 0)
    werte.setdefault("nummer", next(_nr))
    werte.setdefault("art", "ki")
    werte.setdefault("zustand", "wartend")
    werte.setdefault("eingabe", {})
    return Schrittlauf.objects.create(**werte)
