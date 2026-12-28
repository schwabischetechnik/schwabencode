# SPDX-License-Identifier: EUPL-1.2
"""Formulare der schreibenden Seiten (09 §4 „Annahme“, „Entscheidungen“, „Freigabe“, „Chat“),
Baustein W5b-2.

Die Formulare prüfen nur die Form der Eingabe. Ob die Handlung zulässig ist, entscheidet der
Dienst des Kerns; seine Ablehnung zeigt die Ansicht am Formular. Jedes Formular trägt die
Version der Aufgabe, die der Nutzer gesehen hat (`erwartete_version`, 02, A179).

Die Auswahlen spiegeln die Enums der Schemata in `schritte/`; ein Test vergleicht beides.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from django import forms
from django.utils.translation import gettext_lazy as _

from schwabencode_kern.schema import ANNAHME_FELDER

KLASSEN = (("trivial", _("trivial")), ("normal", _("normal")), ("gross", _("groß")))
# Werte wie in den Schritt-Schemata; angezeigt klein wie die Klassen, aber mit Umlaut.
_SPERRLISTE_TEXT = {"abhaengigkeiten": _("abhängigkeiten")}
SPERRLISTE = tuple(
    (w, _SPERRLISTE_TEXT.get(w, w))
    for w in (
        "datenbank",
        "berechtigung",
        "zahlung",
        "deploy",
        "abhaengigkeiten",
        "geheimnisse",
        "produktionsdaten",
        "schwabencode",
        "projekt",
        "ausnahme",
    )
)


def sperrliste_text(werte: Sequence[str]) -> str:
    """Die Sperrliste einer Aufgabe zum Anzeigen, mit denselben Texten wie im Annahmeformular."""
    texte = dict(SPERRLISTE)
    return ", ".join(str(texte.get(w, w)) for w in werte)


ENTWURFSARTEN = (("aufgabe", _("Aufgabe")), ("epic", _("Epic")))
ABSICHTEN = (
    ("defekt", _("Defekt")),
    ("gewollt", _("Gewollt")),
    ("gewollt_aber_unsichtbar", _("Gewollt, aber unsichtbar")),
)
WEGE = (("minimal", _("Minimal")), ("strukturell", _("Strukturell")))
EIGENE = "eigene"
LEERE_UNTERAUFGABEN = 2  # Zeilen zum Ergänzen ohne JavaScript (A620)
HOECHSTENS_UNTERAUFGABEN = 12  # Schema chat-entwurf `maxItems`


def _lf(text: str) -> str:
    """Browser senden Textfelder mit CRLF; das Ergebnis der KI hat LF."""
    return text.replace("\r\n", "\n")


def _zeilen(text: str) -> list[str]:
    return [z.strip() for z in text.splitlines() if z.strip()]


class Versioniert(forms.Form):
    erwartete_version = forms.IntegerField(widget=forms.HiddenInput)


class AnnahmeFormular(Versioniert):
    """Annahme eines Laufs. Änderbar sind nur die Felder aus `schema.ANNAHME_FELDER` des
    Laufschritts (09 Z.92); bei allen anderen Schritten bleibt nur die Version."""

    def __init__(self, kennung: str, ausgabe: Mapping[str, Any] | None, **kw: Any) -> None:
        super().__init__(**kw)
        self.kennung = kennung
        self.ausgabe: Mapping[str, Any] = ausgabe or {}
        self.aenderbar = ANNAHME_FELDER.get(kennung, frozenset())
        self.unteraufgaben_zahl = 0
        a = self.ausgabe
        f = self.fields
        if kennung == "triage":
            f["klasse"] = forms.ChoiceField(label=_("Klasse"), choices=KLASSEN)
            f["begruendung"] = _text(_("Begründung"))
            f["sperrliste"] = forms.MultipleChoiceField(
                label=_("Sperrliste"),
                choices=SPERRLISTE,
                required=False,
                widget=forms.CheckboxSelectMultiple,
            )
            f["unklarheiten"] = _text(_("Unklarheiten (eine je Zeile)"))
            self.initial.update(
                {
                    "klasse": a.get("klasse"),
                    "begruendung": a.get("begruendung", ""),
                    "sperrliste": list(a.get("sperrliste") or []),
                    "unklarheiten": "\n".join(a.get("unklarheiten") or []),
                }
            )
        elif kennung == "chat:entwurf":
            f["art"] = forms.ChoiceField(label=_("Art"), choices=ENTWURFSARTEN)
            f["titel"] = forms.CharField(label=_("Titel"), required=False, strip=True)
            f["beschreibung"] = _text(_("Beschreibung"))
            unter = list(a.get("unteraufgaben") or [])
            anzahl = min(len(unter) + LEERE_UNTERAUFGABEN, HOECHSTENS_UNTERAUFGABEN)
            for i in range(anzahl):
                f[f"unter_titel_{i}"] = forms.CharField(
                    label=_("Titel der Unteraufgabe %(nr)s") % {"nr": i + 1}, required=False
                )
                f[f"unter_beschreibung_{i}"] = _text(
                    _("Beschreibung der Unteraufgabe %(nr)s") % {"nr": i + 1}
                )
                if i < len(unter):
                    self.initial[f"unter_titel_{i}"] = unter[i].get("titel", "")
                    self.initial[f"unter_beschreibung_{i}"] = unter[i].get("beschreibung", "")
            self.unteraufgaben_zahl = anzahl
            f["offene_punkte"] = _text(_("Offene Punkte (einer je Zeile)"))
            self.initial.update(
                {
                    "art": a.get("art"),
                    "titel": a.get("titel", ""),
                    "beschreibung": a.get("beschreibung", ""),
                    "offene_punkte": "\n".join(a.get("offene_punkte") or []),
                }
            )
        elif kennung == "f-ursache":
            kandidaten = [k for k in a.get("kandidaten") or [] if isinstance(k, Mapping)]
            f["gewaehlt"] = forms.TypedChoiceField(
                label=_("Gewählter Kandidat"),
                coerce=int,
                choices=[
                    (k.get("rang"), f"{k.get('rang')} · {k.get('ursache', '')}") for k in kandidaten
                ],
            )
            f["absicht"] = forms.ChoiceField(label=_("Absicht"), choices=ABSICHTEN)
            self.initial.update({"gewaehlt": a.get("gewaehlt"), "absicht": a.get("absicht")})

    def _wert(self, feld: str) -> Any:
        d = self.cleaned_data
        if feld in ("unklarheiten", "offene_punkte"):
            return _zeilen(d.get(feld) or "")
        if feld == "sperrliste":
            return list(d.get(feld) or [])
        if feld == "unteraufgaben":
            liste = []
            for i in range(getattr(self, "unteraufgaben_zahl", 0)):
                titel = (d.get(f"unter_titel_{i}") or "").strip()
                beschreibung = _lf(d.get(f"unter_beschreibung_{i}") or "").strip()
                if titel or beschreibung:
                    liste.append({"titel": titel, "beschreibung": beschreibung})
            return liste
        wert = d.get(feld)
        return _lf(wert) if isinstance(wert, str) else wert

    def geaendert(self) -> dict[str, Any]:
        """Nur die Felder, die sich vom Ergebnis unterscheiden (A621). Die Sperrliste zählt
        als Menge, die Reihenfolge der Kästchen ist keine Änderung."""
        neu: dict[str, Any] = {}
        for feld in sorted(self.aenderbar):
            wert = self._wert(feld)
            alt = self.ausgabe.get(feld)
            if feld == "sperrliste":
                gleich = set(wert) == set(alt or [])
            elif feld in ("unklarheiten", "offene_punkte"):
                # Ein Eintrag mit Zeilenumbruch kommt aus dem Textfeld zerlegt zurück; unverändert
                # abgesendet ist er trotzdem keine Änderung (Kalt-Review W5b-2).
                gleich = wert == _zeilen("\n".join(str(x) for x in alt or []))
            elif isinstance(wert, str):
                gleich = wert == (alt or "").strip() if isinstance(alt, str) else False
            else:
                gleich = wert == alt
            if not gleich:
                neu[feld] = wert
        return neu


def _text(label: Any) -> forms.CharField:
    return forms.CharField(label=label, required=False, widget=forms.Textarea(attrs={"rows": 3}))


class GrundFormular(Versioniert):
    """Zurückweisen und Überspringen: der Grund ist Pflicht (03 §5, 09 Z.92)."""

    grund = forms.CharField(label=_("Grund"), strip=True, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, **kw: Any) -> None:
        # Eigene Kennungen: das Formular steht neben einem zweiten auf derselben Seite.
        kw.setdefault("auto_id", "grund_%s")
        super().__init__(**kw)


class DeployFormular(Versioniert):
    """Deploy auslösen (09 §4 „Deploy“, 10 §5): bei Live den Kurznamen des Projekts als
    Bestätigung; V10 übersteuern nur mit Grund (P+, der Dienst prüft das Recht)."""

    bestaetigung = forms.CharField(
        label=_("Kurzname des Projekts zur Bestätigung"), required=False, strip=True
    )
    uebersteuern_grund = forms.CharField(
        label=_("Grund für bewusstes Zurückgehen (V10 übersteuern)"),
        required=False,
        strip=True,
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, kurz: str | None, **kw: Any) -> None:
        super().__init__(**kw)
        self.kurz = kurz
        if kurz is None:
            del self.fields["bestaetigung"]

    def clean_bestaetigung(self) -> str:
        wert = str(self.cleaned_data.get("bestaetigung") or "")
        if self.kurz is not None and wert != self.kurz:
            raise forms.ValidationError(_("Der Kurzname stimmt nicht."))
        return wert


class EntscheidungenFormular(Versioniert):
    """Je offener Entscheidung eine Auswahl der Optionen oder „Eigene Antwort“ mit Anmerkung
    (05 §10.5). Ausgabe `{antworten: [{nr, gewaehlt, anmerkung}]}`."""

    def __init__(self, entscheidungen: Sequence[Mapping[str, Any]], **kw: Any) -> None:
        super().__init__(**kw)
        self.entscheidungen = list(entscheidungen)
        for e in self.entscheidungen:
            nr = e["nr"]
            wahl = [(o["titel"], f"{o['titel']} · {o['folge']}") for o in e.get("optionen", [])]
            self.fields[f"wahl_{nr}"] = forms.ChoiceField(
                label=_("Auswahl"),
                choices=[*wahl, (EIGENE, _("Eigene Antwort"))],
                widget=forms.RadioSelect,
            )
            self.fields[f"anmerkung_{nr}"] = forms.CharField(
                label=_("Eigene Antwort %(nr)s") % {"nr": nr},
                required=False,
                widget=forms.Textarea(attrs={"rows": 2}),
            )

    def clean(self) -> dict[str, Any]:
        daten = super().clean() or {}
        for e in self.entscheidungen:
            nr = e["nr"]
            if (
                daten.get(f"wahl_{nr}") == EIGENE
                and not (daten.get(f"anmerkung_{nr}") or "").strip()
            ):
                self.add_error(
                    f"anmerkung_{nr}", _("Bei „Eigene Antwort“ ist die Anmerkung Pflicht.")
                )
        return daten

    def ausgabe(self) -> dict[str, Any]:
        d = self.cleaned_data
        antworten = []
        for e in self.entscheidungen:
            nr = e["nr"]
            anmerkung = (d.get(f"anmerkung_{nr}") or "").strip()
            antworten.append(
                {"nr": nr, "gewaehlt": d[f"wahl_{nr}"], "anmerkung": anmerkung or None}
            )
        return {"antworten": antworten}


class FreigebenFormular(Versioniert):
    """„Freigeben“ (05 §10.7, §10.F5). Bei f-freigabe gehört der Weg dazu."""

    def __init__(self, mit_weg: bool, **kw: Any) -> None:
        super().__init__(**kw)
        if mit_weg:
            self.fields["weg"] = forms.ChoiceField(
                label=_("Weg"), choices=WEGE, widget=forms.RadioSelect
            )


class NachrichtFormular(Versioniert):
    text = forms.CharField(
        label=_("Nachricht"), strip=True, widget=forms.Textarea(attrs={"rows": 4})
    )
