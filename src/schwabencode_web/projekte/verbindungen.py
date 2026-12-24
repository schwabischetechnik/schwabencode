# SPDX-License-Identifier: EUPL-1.2
"""Verbindungen der Instanz (09 §4 „Verbindungen“, 02 §2 „Inhalt je Art“, 04 §7, §8, 07 §3).

- `FELDER`: je Art die Angaben aus 02 §2 mit Pflicht und Vorgabe; daraus entsteht das Formular.
- Dienstfunktionen prüfen `INSTANZ_VERWALTEN` selbst (09 §3). Geheimnisse gehen nur über
  `geheimnisse.py`; angezeigt wird nur „gesetzt“ oder „leer“ (A487).
- `werkzeuge`: die Netz-Werkzeuge (Forgejo-Client, ssh, git). Tests setzen Scheine ein.
"""

import base64
import binascii
import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from schwabencode_kern import forgejo, git, ssh
from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt
from schwabencode_kern.pruefungen.typen import Befehlsergebnis
from schwabencode_kern.rollen import Aktion
from schwabencode_web.forgejo.dienste import SystemUhr, forgejo_fuer
from schwabencode_web.forgejo.models import Ratenstand
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte.geheimnisse import (
    EntschluesselnInWeb,
    entschluesseln,
    verschluesseln,
)
from schwabencode_web.projekte.models import (
    BESTANDEN,
    Modellprofil,
    Projekt,
    Verbindung,
    VerbindungArt,
)
from schwabencode_web.rechte import verlangen

TEXT, ZAHL, GANZ, AUSWAHL, MEHRZEILIG = "text", "zahl", "ganz", "auswahl", "mehrzeilig"
SCHEMA_MODI = ("json_schema", "json_object", "keiner")


@dataclass(frozen=True)
class Feld:
    """Eine Angabe einer Verbindung. `pflicht` falsch heißt „leer erlaubt“ oder „hat Vorgabe“."""

    name: str
    beschriftung: str
    geheim: bool = False
    pflicht: bool = True
    art: str = TEXT
    vorgabe: Any = None


def _f(name: str, text: str, **kw: Any) -> Feld:
    return Feld(name, text, **kw)


FELDER: dict[str, tuple[Feld, ...]] = {
    VerbindungArt.FORGEJO: (
        _f("basis_url", "Basis-Adresse"),
        _f("proxy_url", "Proxy-Adresse", pflicht=False),
        _f("anfragen_je_sekunde", "Anfragen je Sekunde", pflicht=False, art=ZAHL, vorgabe=2.0),
        _f("stoss", "Stoß", pflicht=False, art=GANZ, vorgabe=5),
        _f("zeitlimit_s", "Zeitlimit in Sekunden", pflicht=False, art=ZAHL, vorgabe=30),
        _f("bot_name", "Anmeldename des Bot-Kontos"),
        _f("kommentar_token", "Kommentar-Schlüssel", geheim=True),
        _f("code_token", "Code-Schlüssel", geheim=True),
        _f(
            "client_zertifikat_pem",
            "Client-Zertifikat (PEM)",
            geheim=True,
            pflicht=False,
            art=MEHRZEILIG,
        ),
        _f(
            "client_schluessel_pem",
            "Client-Schlüssel (PEM)",
            geheim=True,
            pflicht=False,
            art=MEHRZEILIG,
        ),
        _f("ca_pem", "Zertifizierungsstelle (PEM)", geheim=True, pflicht=False, art=MEHRZEILIG),
    ),
    VerbindungArt.SSH: (
        _f("host", "Host"),
        _f("port", "Port", pflicht=False, art=GANZ, vorgabe=22),
        _f("benutzer", "Benutzer"),
        _f("hostschluessel", "Hostschlüssel (eine Zeile im Format von known_hosts)"),
        _f(
            "privater_schluessel",
            "Privater Schlüssel (OpenSSH, ohne Passphrase)",
            geheim=True,
            art=MEHRZEILIG,
        ),
    ),
    VerbindungArt.LLM: (
        _f("basis_url", "Basis-Adresse (endet auf /v1)"),
        _f("zeitlimit_s", "Zeitlimit in Sekunden", pflicht=False, art=GANZ, vorgabe=600),
        _f("gleichzeitig", "Gleichzeitige Anfragen", pflicht=False, art=GANZ, vorgabe=1),
        _f("schema_modus", "Schema-Modus", pflicht=False, art=AUSWAHL, vorgabe="json_schema"),
        _f("api_schluessel", "API-Schlüssel", geheim=True, pflicht=False),
    ),
}


def feld(art: str, name: str) -> Feld | None:
    return next((f for f in FELDER.get(art, ()) if f.name == name), None)


def _leeren(f: Feld) -> str:
    return f"{f.name}_leeren"


# --- Werkzeuge (Netz); in Tests durch Scheine ersetzt -------------------------------------------


def _ssh_befehle(v: ssh.SshVerbindung, befehle: Sequence[Sequence[str]]) -> list[Befehlsergebnis]:
    """Eine SSH-Sitzung: erst `ssh.testen`, gelingt es, dann jeder Befehl (Zeitlimit 900 s, das
    Laden eines Abbilds eingeschlossen). Liefert die Ergebnisse in dieser Reihenfolge."""
    with ssh.sitzung(v, Path(settings.SC_DATENVERZEICHNIS)) as lauf:
        ergebnisse = [ssh.testen(lauf)]
        if ergebnisse[0].exit_code != 0:
            return ergebnisse
        for argv in befehle:
            ergebnisse.append(ssh.ausfuehren(lauf, argv, zeitlimit_s=900))
        return ergebnisse


@dataclass
class Werkzeuge:
    forgejo: Callable[[Verbindung], forgejo.Forgejo]
    ssh_befehle: Callable[[ssh.SshVerbindung, Sequence[Sequence[str]]], list[Befehlsergebnis]]
    hostschluessel: Callable[[str, int], list[str]]
    git_fern_pruefen: Callable[[git.GitZugang], dict[str, str]]
    git_spiegel: Callable[[git.GitZugang], None]
    git_datei_lesen: Callable[[git.Lesezugang, str, str], bytes]


def _forgejo_client(v: Verbindung) -> forgejo.Forgejo:
    return forgejo_fuer(v, uhr=SystemUhr())


werkzeuge = Werkzeuge(
    forgejo=_forgejo_client,
    ssh_befehle=_ssh_befehle,
    hostschluessel=ssh.hostschluessel_abrufen,
    git_fern_pruefen=git.fern_pruefen,
    git_spiegel=partial(git.spiegel_aktualisieren, laufende_zweige=()),
    git_datei_lesen=git.datei_lesen,
)


# --- Formular ------------------------------------------------------------------------------------


class VerbindungFormular(forms.Form):
    """Formular einer Art nach `FELDER`. Geheimnisse werden nie vorbelegt: Ein leeres Feld lässt
    den gespeicherten Wert stehen, „leeren“ gibt es nur für Felder mit „leer erlaubt“ (A487)."""

    name = forms.CharField(label=gettext_lazy("Name"))

    def __init__(self, art: str, *args: Any, verbindung: Verbindung | None = None, **kw: Any):
        super().__init__(*args, **kw)
        self.art = art
        self.verbindung = verbindung
        gesetzt = _gesetzt(verbindung) if verbindung is not None else {}
        einstellungen: Mapping[str, Any] = verbindung.einstellungen if verbindung else {}
        if verbindung is not None:
            self.initial["name"] = verbindung.name
        for f in FELDER[art]:
            if f.geheim:
                self._geheimfeld(f, gesetzt, neu=verbindung is None)
                continue
            self.fields[f.name] = _formularfeld(f)
            wert = einstellungen.get(f.name, f.vorgabe)
            self.initial[f.name] = "" if wert is None else wert

    def _geheimfeld(self, f: Feld, gesetzt: Mapping[str, bool], *, neu: bool) -> None:
        widget: forms.Widget = (
            forms.Textarea(attrs={"rows": 4, "autocomplete": "off"})
            if f.art == MEHRZEILIG
            else forms.PasswordInput(render_value=False, attrs={"autocomplete": "off"})
        )
        zustand = _("gesetzt") if gesetzt.get(f.name) else _("leer")
        hilfe = _("Neu setzen; leer lassen heißt unverändert.") if not neu else ""
        self.fields[f.name] = forms.CharField(
            label=f.beschriftung,
            required=neu and f.pflicht,
            strip=False,
            widget=widget,
            help_text=f"{_('Zurzeit')}: {zustand}. {hilfe}".strip(),
        )
        if not neu and not f.pflicht:
            self.fields[_leeren(f)] = forms.BooleanField(
                label=_("%(feld)s leeren") % {"feld": f.beschriftung}, required=False
            )

    def clean(self) -> dict[str, Any]:
        daten = super().clean() or {}
        try:
            _pruefen(self.art, daten)
        except ValidationError as fehler:
            self.add_error(None, fehler)
        return daten


def _formularfeld(f: Feld) -> forms.Field:
    kw: dict[str, Any] = {"label": f.beschriftung, "required": f.pflicht}
    if f.art == GANZ:
        return forms.IntegerField(min_value=1, **kw)
    if f.art == ZAHL:
        return forms.FloatField(min_value=0.001, **kw)
    if f.art == AUSWAHL:
        return forms.ChoiceField(choices=[(m, m) for m in SCHEMA_MODI], **kw)
    return forms.CharField(**kw)


def _pruefen(art: str, daten: Mapping[str, Any]) -> None:
    """Regeln je Art aus 02 §2 und 07 §3, soweit das Formular sie nicht schon kennt."""
    fehler: dict[str, str] = {}
    if art == VerbindungArt.LLM:
        if not str(daten.get("basis_url") or "").rstrip("/").endswith("/v1"):
            fehler["basis_url"] = _("Die Adresse muss auf /v1 enden.")
    if art in (VerbindungArt.FORGEJO, VerbindungArt.LLM):
        if not str(daten.get("basis_url") or "").startswith(("https://", "http://")):
            fehler.setdefault("basis_url", _("Die Adresse braucht das Schema https oder http."))
    if art == VerbindungArt.FORGEJO and "@" in str(daten.get("proxy_url") or ""):
        # Kein Geheimfeld: die Adresse stünde lesbar in der Datenbank und im argv von git.
        fehler["proxy_url"] = _("Die Proxy-Adresse darf keinen Nutzer und kein Kennwort enthalten.")
    if art == VerbindungArt.SSH:
        try:
            ssh.SshVerbindung(
                host=str(daten.get("host") or ""),
                port=int(daten.get("port") or 22),
                benutzer=str(daten.get("benutzer") or ""),
                schluessel="",
                hostschluessel=str(daten.get("hostschluessel") or ""),
            )
        except ValueError as e:
            fehler["__all__"] = str(e)
    if fehler:
        raise ValidationError(fehler)


def _gesetzt(v: Verbindung) -> dict[str, bool]:
    try:
        return {k: bool(w) for k, w in geheimnisse_lesen(v).items()}
    except ValueError:
        return {}


def geheimnisse_lesen(v: Verbindung) -> dict[str, Any]:
    """Die entschlüsselten Geheimnisse; unlesbar ergibt `ValueError` (fremder Schlüssel)."""
    try:
        return entschluesseln(v.geheimnisse)
    except EntschluesselnInWeb:  # der Schlagbaum wird nie zu „unlesbar“ (01 §8)
        raise
    except Exception as e:  # InvalidToken, kaputtes JSON
        raise ValueError(_("Geheimnisse nicht lesbar")) from e


def projektgeheimnisse(projekt: Projekt) -> tuple[str, ...]:
    """Die nicht leeren Geheimwerte aller Verbindungen, die das Projekt nutzt: Forgejo, Sandbox,
    ssh je Umgebung und die Verbindungen der Modellprofile von Projekt und Instanz. Sie gehen als
    `bekannt` in die Schwärzung des Eingabepakets (01 §8, A832). Eine unlesbare Verbindung trägt
    nichts bei; die Muster schwärzen trotzdem."""
    profile = Modellprofil.objects.select_related("verbindung").filter(
        Q(projekt=projekt) | Q(projekt__isnull=True)
    )
    verbindungen = [
        projekt.forgejo,
        projekt.sandbox,
        *(u.ssh for u in projekt.umgebungen.select_related("ssh")),
        *(p.verbindung for p in profile),
    ]
    werte: list[str] = []
    for v in verbindungen:
        if v is None:
            continue
        try:
            g = geheimnisse_lesen(v)
        except ValueError:
            continue
        werte.extend(w for w in g.values() if isinstance(w, str) and w)
    return tuple(dict.fromkeys(werte))


def _geheimwert(f: Feld, wert: str) -> str:
    """Mehrzeilige Werte (PEM, OpenSSH): Zeilenenden `\n` und genau ein Zeilenende am Schluss,
    sonst lehnt OpenSSH den Schlüssel ab. Einzeilige: ohne Leerraum außen."""
    if f.art != MEHRZEILIG:
        return wert.strip()
    text = wert.replace("\r\n", "\n").strip()
    return text + "\n" if text else ""


# --- Dienstfunktionen -----------------------------------------------------------------------------


def _werte(
    art: str, daten: Mapping[str, Any], alt: Mapping[str, Any] | None
) -> tuple[dict[str, Any], dict[str, Any]]:
    einstellungen: dict[str, Any] = {}
    geheim: dict[str, Any] = dict(alt or {})
    for f in FELDER[art]:
        wert = daten.get(f.name)
        if not f.geheim:
            leer = wert is None or wert == ""
            einstellungen[f.name] = (f.vorgabe if f.vorgabe is not None else "") if leer else wert
            continue
        neu = _geheimwert(f, str(wert or ""))
        if neu:
            geheim[f.name] = neu
        elif not f.pflicht and daten.get(_leeren(f)):
            geheim[f.name] = ""
        elif f.name not in geheim:
            if f.pflicht:
                raise ValidationError({f.name: _("Dieses Feld ist zwingend erforderlich.")})
            geheim[f.name] = ""
    return einstellungen, geheim


def _speichern(v: Verbindung) -> None:
    v.full_clean()
    try:
        with transaction.atomic():
            v.save()
    except IntegrityError as fehler:
        raise ValidationError(_("Gleichzeitig geändert, bitte neu laden.")) from fehler


def verbindung_anlegen(nutzer: Nutzer, art: str, daten: Mapping[str, Any]) -> Verbindung:
    verlangen(nutzer, None, Aktion.INSTANZ_VERWALTEN)
    if art not in FELDER:
        raise ValidationError(_("Unbekannte Art: %(art)s") % {"art": art})
    einstellungen, geheim = _werte(art, daten, None)
    v = Verbindung(
        name=str(daten["name"]).strip(),
        art=art,
        einstellungen=einstellungen,
        geheimnisse=verschluesseln(geheim),
    )
    _speichern(v)
    return v


def verbindung_aendern(nutzer: Nutzer, v: Verbindung, daten: Mapping[str, Any]) -> Verbindung:
    """Ändert Name und Angaben; `art` bleibt fest. Leere Geheimnisfelder bleiben unverändert."""
    verlangen(nutzer, None, Aktion.INSTANZ_VERWALTEN)
    with transaction.atomic():
        aktuell = Verbindung.objects.select_for_update().get(pk=v.pk)
        try:
            alt = geheimnisse_lesen(aktuell)
        except ValueError:
            alt = {}  # unlesbar: nur neu gesetzte Werte gelten, Pflichtwerte werden verlangt
        einstellungen, geheim = _werte(aktuell.art, daten, alt)
        aktuell.name = str(daten["name"]).strip()
        aktuell.einstellungen = einstellungen
        aktuell.geheimnisse = verschluesseln(geheim)
        _speichern(aktuell)
    return aktuell


@dataclass(frozen=True)
class Pruefzeile:
    """Eine Zeile der Ergebnisliste von „Verbindung testen“ und „Projekt einrichten“ (04 §8)."""

    schritt: str
    ok: bool
    meldung: str = ""


def fehlertext(e: BaseException) -> str:
    text = str(e).strip()
    return kuerzen_geschwaerzt(f"{type(e).__name__}: {text}" if text else type(e).__name__, 500)


def forgejo_pruefen(f: forgejo.Forgejo, bot_name: str) -> list[Pruefzeile]:
    """04 §8 Schritte 1–2; hält beim ersten Fehler an."""
    zeilen: list[Pruefzeile] = []
    try:
        f.version()
        zeilen.append(Pruefzeile(_("1 Erreichbarkeit (GET /version ohne Schlüssel)"), True))
        for schluessel, name in (
            (forgejo.Schluessel.KOMMENTAR, _("Kommentar-Schlüssel")),
            (forgejo.Schluessel.CODE, _("Code-Schlüssel")),
        ):
            schritt = _("2 Anmeldename mit %(s)s (GET /user)") % {"s": name}
            login = (f.nutzer(schluessel) or {}).get("login")
            if login != bot_name:
                meldung = _("gemeldet %(ist)s, erwartet %(soll)s") % {
                    "ist": login,
                    "soll": bot_name,
                }
                zeilen.append(Pruefzeile(schritt, False, meldung))
                return zeilen
            zeilen.append(Pruefzeile(schritt, True))
    except Exception as e:  # jeder Fehler wird eine Zeile, die Prüfung endet
        schritt = _("2 Anmeldename (GET /user)") if zeilen else _("1 Erreichbarkeit")
        zeilen.append(Pruefzeile(schritt, False, fehlertext(e)))
    return zeilen


def ssh_verbindung(v: Verbindung) -> ssh.SshVerbindung:
    e: Mapping[str, Any] = v.einstellungen
    return ssh.SshVerbindung(
        host=str(e.get("host") or ""),
        port=int(e.get("port") or 22),
        benutzer=str(e.get("benutzer") or ""),
        schluessel=str(geheimnisse_lesen(v).get("privater_schluessel") or ""),
        hostschluessel=str(e.get("hostschluessel") or ""),
    )


def befehlszeile(schritt: str, ergebnis: Befehlsergebnis) -> Pruefzeile:
    if ergebnis.exit_code == 0:
        return Pruefzeile(schritt, True)
    text = kuerzen_geschwaerzt(ergebnis.ausgabe.strip(), 500, ende=True) or _("Exit-Code %(c)s") % {
        "c": ergebnis.exit_code
    }
    return Pruefzeile(schritt, False, text)


def ssh_pruefen(v: Verbindung) -> list[Pruefzeile]:
    """07 §3 „Verbindung testen“: `true` über SSH."""
    schritt = _("SSH-Verbindung (true)")
    try:
        ergebnisse = werkzeuge.ssh_befehle(ssh_verbindung(v), [])
    except Exception as e:
        return [Pruefzeile(schritt, False, fehlertext(e))]
    return [befehlszeile(schritt, ergebnisse[0])]


def verbindung_testen(nutzer: Nutzer, v: Verbindung) -> list[Pruefzeile]:
    """„Verbindung testen“ (04 §8 Schritte 1–2, 07 §3); das Ergebnis wird gespeichert."""
    verlangen(nutzer, None, Aktion.INSTANZ_VERWALTEN)
    if v.art == VerbindungArt.FORGEJO:
        try:
            client = werkzeuge.forgejo(v)
        except Exception as e:
            zeilen = [Pruefzeile(_("Verbindung laden"), False, fehlertext(e))]
        else:
            zeilen = forgejo_pruefen(client, str(v.einstellungen.get("bot_name") or ""))
    elif v.art == VerbindungArt.SSH:
        zeilen = ssh_pruefen(v)
    else:
        raise ValidationError(_("Für diese Art gibt es keinen Test."))
    pruefung_speichern(v, zeilen)
    return zeilen


def pruefung_speichern(v: Verbindung, zeilen: Sequence[Pruefzeile]) -> None:
    """Hält Zeit und Ergebnis eines Tests an der Verbindung fest (02 §2, 10 §3 V4). Das erste
    Wort jeder Zeile ist fest, nicht übersetzt: `zuletzt_bestanden` liest es zurück."""
    text = "\n".join(
        f"{BESTANDEN if z.ok else 'Fehler'}: {z.schritt}" + (f": {z.meldung}" if z.meldung else "")
        for z in zeilen
    )
    Verbindung.objects.filter(pk=v.pk).update(
        zuletzt_geprueft_am=timezone.now(), zuletzt_geprueft_ergebnis=text
    )


@dataclass(frozen=True)
class Hostschluessel:
    zeile: str
    fingerabdruck: str


def fingerabdruck(zeile: str) -> str:
    """`SHA256:<base64>` des Schlüssels einer known_hosts-Zeile, wie `ssh-keygen -l` es zeigt."""
    teile = zeile.split()
    try:
        roh = base64.b64decode(teile[2], validate=True)
    except (IndexError, binascii.Error):
        return _("unlesbar")
    return "SHA256:" + base64.b64encode(hashlib.sha256(roh).digest()).decode().rstrip("=")


def hostschluessel_abrufen(nutzer: Nutzer, v: Verbindung) -> list[Hostschluessel]:
    """`ssh-keyscan` (07 §3): nur anzeigen; gespeichert wird erst nach Bestätigung."""
    verlangen(nutzer, None, Aktion.INSTANZ_VERWALTEN)
    e: Mapping[str, Any] = v.einstellungen
    zeilen = werkzeuge.hostschluessel(str(e.get("host") or ""), int(e.get("port") or 22))
    return [Hostschluessel(z, fingerabdruck(z)) for z in zeilen]


def hostschluessel_uebernehmen(nutzer: Nutzer, v: Verbindung, zeile: str) -> None:
    verlangen(nutzer, None, Aktion.INSTANZ_VERWALTEN)
    zeile = zeile.strip()
    if not zeile or "\n" in zeile:
        raise ValidationError(_("Hostschlüssel muss genau eine Zeile sein."))
    with transaction.atomic():
        aktuell = Verbindung.objects.select_for_update().get(pk=v.pk)
        aktuell.einstellungen = {**aktuell.einstellungen, "hostschluessel": zeile}
        aktuell.save(update_fields=["einstellungen", "geaendert_am"])


def gesperrt_bis(v: Verbindung, jetzt: datetime | None = None) -> datetime | None:
    bis = Ratenstand.objects.filter(verbindung=v).values_list("gesperrt_bis", flat=True).first()
    return bis if bis is not None and (jetzt or timezone.now()) < bis else None


def sperre_aufheben(nutzer: Nutzer, v: Verbindung) -> None:
    """„Sperre aufheben“ (04 §7): `gesperrt_bis` leer, die Folge auf 0; `sperrstufe` bleibt,
    eine erneute Sperre dauert also eine Stufe länger (A487)."""
    verlangen(nutzer, None, Aktion.INSTANZ_VERWALTEN)
    Ratenstand.objects.filter(verbindung=v).update(
        gesperrt_bis=None, ablehnungen_in_folge=0, geaendert_am=timezone.now()
    )
