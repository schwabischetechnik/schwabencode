# SPDX-License-Identifier: EUPL-1.2
"""Formulare der Einrichtung und der Instanzseiten (09 §4).

Die Formulare prüfen die Eingabe und zeigen Fehler am Feld. Gespeichert wird nur über die
Dienstfunktionen in `dienste.py`, die das Recht und die Regeln aus 02 noch einmal prüfen.
"""

from typing import Any

from django import forms
from django.core.validators import RegexValidator
from django.utils.translation import gettext_lazy

from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte import dienste
from schwabencode_web.projekte.models import (
    KURZ_MUSTER,
    Modellprofil,
    Projekt,
    RolleName,
    Umgebung,
)

KURZ_HINWEIS = gettext_lazy("2 bis 30 Zeichen: Kleinbuchstaben a–z, Ziffern und Bindestrich.")
# Ohne eigene Beschriftung bildet Django sie aus dem Feldnamen („Repo besitzer“).
BESCHRIFTUNGEN = {
    "kurz": gettext_lazy("Kurzname"),
    "repo_besitzer": gettext_lazy("Repo-Besitzer"),
    "repo_name": gettext_lazy("Repo-Name"),
    "sandbox_laufzeit": gettext_lazy("Sandbox-Laufzeit"),
    "vier_augen": gettext_lazy("Vier-Augen-Prinzip"),
    "ssh": gettext_lazy("SSH-Verbindung"),
    "eingabe_budget": gettext_lazy("Eingabebudget"),
    "ausgabe_budget": gettext_lazy("Ausgabebudget"),
    "zeichen_je_token": gettext_lazy("Zeichen je Token"),
}


# `forms.ModelForm` ohne Typparameter: zur Laufzeit ist die Klasse nicht generisch
# (django-stubs-ext gehört nicht zur Laufzeit, vgl. `verwaltung.py`).
class ProjektAnlegenFormular(forms.ModelForm):
    class Meta:
        model = Projekt
        fields = dienste.ANLEGEN
        labels = BESCHRIFTUNGEN
        help_texts = {"kurz": KURZ_HINWEIS}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["kurz"].validators.append(RegexValidator(KURZ_MUSTER, KURZ_HINWEIS))


class StammdatenFormular(forms.ModelForm):
    class Meta:
        model = Projekt
        fields = dienste.STAMMDATEN
        labels = BESCHRIFTUNGEN


class ArbeitsortFormular(forms.ModelForm):
    class Meta:
        model = Projekt
        fields = dienste.ARBEITSORT
        labels = BESCHRIFTUNGEN


class VerbindungenFormular(forms.ModelForm):
    """Forgejo-Verbindung umhängen (A488); wählbar sind nur Verbindungen der Art forgejo."""

    class Meta:
        model = Projekt
        fields = dienste.VERBINDUNGEN


class UmgebungFormular(forms.ModelForm):
    # Namen der Befehle aus `projekt.toml` als Text mit Komma; gespeichert als Liste (02).
    erlaubte_befehle = forms.CharField(
        required=False,
        label=gettext_lazy("Erlaubte Befehle"),
        help_text=gettext_lazy(
            "Durch Komma getrennt. Leer: alle Befehle aus projekt.toml. "
            "Bei dev muss eine gefüllte Liste test und lint enthalten."
        ),
    )

    class Meta:
        model = Umgebung
        fields = dienste.UMGEBUNG
        labels = BESCHRIFTUNGEN

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.initial["erlaubte_befehle"] = ", ".join(self.instance.erlaubte_befehle or [])

    def clean_erlaubte_befehle(self) -> list[str]:
        text: str = self.cleaned_data["erlaubte_befehle"]
        return [teil.strip() for teil in text.split(",") if teil.strip()]


class RolleFormular(forms.Form):
    nutzer = forms.ModelChoiceField(
        queryset=Nutzer.objects.filter(is_active=True).order_by("username"),
        label=gettext_lazy("Nutzer"),
    )
    rolle = forms.ChoiceField(choices=RolleName.choices, label=gettext_lazy("Rolle"))


class ProfilFormular(forms.ModelForm):
    class Meta:
        model = Modellprofil
        fields = dienste.PROFIL
        labels = BESCHRIFTUNGEN
