# SPDX-License-Identifier: EUPL-1.2
"""Der Text einer Outbox-Zeile des Kerns, gebaut beim Senden (04 §4, §5; A425, A444).

Der Kern legt Zeilen mit Kennungen an (`{"lauf": id}`, `{"hinweis": …}`, `{"plan": true}`, Titel und
Beschreibung). Der Versand macht daraus, was Forgejo bekommt: Kommentare mit Kopf, Zeile
„Ausgeführt von“, lesbarem Teil (`kommentar.lesbar` mit den Stati der Befund-Sätze) und
Maschinenblock, Beschreibungen nach 04 §4, Etiketten aus `kommentar.soll_etiketten`. Die gesendete
Zeile trägt den Text danach; er ist das Soll des Abgleichs (04 §9, Zeilen 1, 5, 6).

Zeilen ohne Kern-Daten (Abgleich, Zeilen mit fertigem Text) bleiben unverändert.
"""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from django.conf import settings

from schwabencode_kern import befund as kern_befund
from schwabencode_kern import forgejo, kommentar
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt
from schwabencode_kern.zustand import LaufArt, LaufZustand, PauseGrund, grundkennung, schritt
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben.speicher import KERN, DjangoSpeicher, stand_der_aufgabe
from schwabencode_web.forgejo.models import Aktion, Outbox

CHATVERLAUF_MAX = 20000  # 04 §5: Sammelkommentar gekürzt auf 20000 Zeichen
KEIN_PLAN = "Noch kein freigegebener Plan."
_FREIGABEN = ("plan-freigabe", "f-freigabe")
_EPIC_ANFANG = "<!-- schwabencode:epic:anfang -->"
_EPIC_ENDE = "<!-- schwabencode:epic:ende -->"


def aufbereiten(zeile: Outbox) -> dict[str, Any]:
    nutzlast = dict(zeile.nutzlast)
    if KERN not in nutzlast:
        return nutzlast
    if zeile.aktion in (Aktion.KOMMENTAR_ANLEGEN, Aktion.KOMMENTAR_AENDERN):
        if zeile.lauf is not None:
            nutzlast["text"] = laufkommentar(zeile)
        elif "hinweis" in nutzlast:
            nutzlast["text"] = hinweiskommentar(zeile)
    elif zeile.aktion == Aktion.ISSUE_ANLEGEN:
        nutzlast.update(_issue(zeile))
    elif zeile.aktion == Aktion.ISSUE_AENDERN and nutzlast.get("plan"):
        assert zeile.aufgabe is not None
        nutzlast["text"] = beschreibung(zeile.aufgabe)
    return nutzlast


# --- Hilfen ------------------------------------------------------------------------------------


def _speicher(zeile: Outbox) -> DjangoSpeicher:
    return DjangoSpeicher(zeile.projekt)


def _at(name: str | None) -> str:
    return f"@{name}" if name else ""


# Aufforderung je Art, wenn die Meldung des Kerns keinen Text trägt (04 §5 Beispiel, 09 §6).
_AUFFORDERUNG = {
    "handarbeit_offen": "Bitte den Schritt bearbeiten.",
    "annahme_offen": "Bitte das Ergebnis annehmen oder zurückweisen.",
    "entscheidung_offen": "Bitte Entscheidungen treffen.",
    "freigabe_offen": "Bitte freigeben.",
    "lauf_fehlgeschlagen": "Der Lauf ist fehlgeschlagen.",
    "merge_offen": "Bitte den Pull-Request mergen.",
    "deploy_bereit": "Bitte das Deploy auslösen.",
    "live_bereit": "Bitte live stellen.",
    "abgeschlossen": "Die Aufgabe ist abgeschlossen.",
}
# Kennungen des Kerns für „kein Mensch“ in `von` (dienst.py `_hinweis`): kein `@name` (04 §5).
_PROGRAMM = {"programm", "abgleich", "outbox"}


def _erwaehnung(zeile: Outbox) -> str:
    """Die Zeile `@a @b: <Aufforderung>` (04 §5 „Erwähnung“, 09 §6 Nr. 1, A449). Die Empfänger
    hat der Speicher am Ende des Ereignisses in die Zeile geschrieben."""
    e = zeile.nutzlast[KERN].get("erwaehnung")
    if not e or not e.get("nutzer"):
        return ""
    texte = dict.fromkeys(
        str(m.get("text") or _AUFFORDERUNG.get(str(m.get("art")), "")) for m in e["meldungen"]
    )
    namen = " ".join(_at(str(n)) for n in e["nutzer"])
    aufforderung = " ".join(t for t in texte if t)
    return f"{namen}: {aufforderung}" if aufforderung else namen


def _von(name: str) -> str:
    return "Programm" if name in _PROGRAMM else _at(name)


def _dauer(ms: int) -> str:
    sekunden = round(ms / 1000)
    minuten, sekunden = divmod(sekunden, 60)
    return f"{minuten} min {sekunden} s" if minuten else f"{sekunden} s"


# --- Laufkommentar (04 §5) ---------------------------------------------------------------------


def _kopf(lauf: Lauf) -> str:
    s = schritt(lauf.schritt)
    zusatz = lauf.schritt.partition(":")[2]
    titel = f"{s.titel}: {zusatz}" if zusatz else s.titel
    return f"### Schritt {s.nr} · {titel} · Runde {lauf.runde} · {lauf.zustand.value}"


def _ausgefuehrt(lauf: Lauf) -> str:
    if lauf.art is LaufArt.KI:
        teile = [f"Profil `{lauf.modellprofil}`"] if lauf.modellprofil else []
        teile += [f"Modell `{lauf.modell}`"] if lauf.modell else []
        wer = "KI" + (f" ({', '.join(teile)})" if teile else "")
    elif lauf.art is LaufArt.MENSCH:
        wer = _at(lauf.ausgefuehrt_von) or "Mensch"
    elif lauf.art is LaufArt.PROGRAMM:
        wer = "Programm"
    else:
        von = _at(lauf.ausgeloest_von or lauf.entschieden_von)
        wer = f"übersprungen von {von}: {lauf.grund}" if von else f"übersprungen: {lauf.grund}"
    zeile = f"**Ausgeführt von:** {wer}"
    if lauf.ausgeloest_von and lauf.art is not LaufArt.UEBERSPRUNGEN:
        zeile += f" · **Ausgelöst von:** {_at(lauf.ausgeloest_von)}"
    if lauf.dauer_ms is not None:
        zeile += f" · **Dauer:** {_dauer(lauf.dauer_ms)}"
    return zeile


def _befund_eintraege(
    lauf: Lauf, ausgabe: Mapping[str, Any], saetze: Sequence[kern_befund.BefundSatz]
) -> tuple[list[dict[str, Any]], list[kern_befund.BefundSatz | None]]:
    """Je Eintrag von `ausgabe.befunde` der Befund (als Dict für `lesbar`) und sein Satz.

    Prüfschritte melden den Befund selbst, sein Satz hat den Fingerabdruck daraus (05 §6). Der
    Schritt `befunde` nennt nur Fingerabdruck und Status; den Inhalt hat der Satz."""
    nach_fp = {s.fingerabdruck: s for s in saetze}
    gruppe = "plan" if grundkennung(lauf.schritt) == "plan-review" else "code"
    eintraege: list[dict[str, Any]] = []
    zu: list[kern_befund.BefundSatz | None] = []
    for d in ausgabe.get("befunde", ()):
        if "titel" in d:
            satz = nach_fp.get(kern_befund.fingerabdruck(kern_befund.aus_dict(d), gruppe))
            eintraege.append(dict(d))
        else:
            satz = nach_fp.get(str(d.get("fingerabdruck")))
            if satz is None:
                continue
            eintraege.append(kern_befund.als_dict(satz.befund))
        zu.append(satz)
    return eintraege, zu


def _planschritt_dateien(a: Aufgabe, kennung: str) -> list[str] | None:
    """Bei `umsetzung:<n>` die Dateien des Planschritts n, bei `umsetzung:n<k>` die des
    Nacharbeit-Schritts k (05 §10 `umsetzung`, Regel 12, A235). Sonst ohne Vermerk."""
    if grundkennung(kennung) != "umsetzung":
        return None
    teil = kennung.partition(":")[2]
    schritte: Sequence[Mapping[str, Any]]
    if teil.startswith("n") and teil[1:].isdigit():
        schritte, nr = a.nacharbeit, int(teil[1:])
    elif teil.isdigit() and a.plan is not None:
        schritte, nr = a.plan.get("schritte", ()), int(teil)
    else:
        return None
    for s in schritte:
        if s.get("nr") == nr:
            return [str(d) for d in s.get("dateien", ())]
    return None


def laufkommentar(zeile: Outbox) -> str:
    assert zeile.lauf is not None and zeile.aufgabe is not None
    sp = _speicher(zeile)
    a = sp.aufgabe_lesen(zeile.aufgabe.pk)
    kern = zeile.nutzlast[KERN]
    lauf = next(x for x in sp.laeufe(a.id) if x.id == zeile.lauf.pk)
    # Zustand und Stand beim Anlegen der Zeile, also nach der Wirkung (04 §5, A445).
    lauf = replace(lauf, zustand=LaufZustand(kern.get("zustand", lauf.zustand.value)))
    saetze = sp.befunde(a.id, lauf.runde)
    eintraege, zu = _befund_eintraege(lauf, lauf.ausgabe, saetze)
    ausgabe = {**lauf.ausgabe, "befunde": eintraege} if "befunde" in lauf.ausgabe else lauf.ausgabe
    stati = {i: s.status.value for i, s in enumerate(zu) if s is not None}
    gruende = {i: s.status_grund for i, s in enumerate(zu) if s is not None and s.status_grund}
    entschieden = {i: s.entschieden_von for i, s in enumerate(zu) if s and s.entschieden_von}
    lesbar = (
        kommentar.lesbar(
            lauf.schritt,
            ausgabe,
            stati,
            gruende=gruende,
            entschieden_von=entschieden,
            planschritt_dateien=_planschritt_dateien(a, lauf.schritt),
        )
        if ausgabe
        else (f"Grund: {lauf.grund}" if lauf.grund else "")
    )
    if lauf.fehler:
        lesbar = "\n\n".join(t for t in (lesbar, f"Fehler: {lauf.fehler}") if t)
    daten = {
        "lauf": lauf.nummer,
        "schritt": lauf.schritt,
        "runde": lauf.runde,
        "art": lauf.art.value,
        "zustand": lauf.zustand.value,
        "eingabe_hash": lauf.eingabe_hash,
        "definition_hash": lauf.definition_hash,
        "definition_quelle": lauf.definition_quelle,
        "modellprofil": lauf.modellprofil,
        "modell": lauf.modell,
        "gekuerzt": lauf.gekuerzt,
        "dauer_ms": lauf.dauer_ms,
        "ausgeloest_von": lauf.ausgeloest_von,
        "ausgefuehrt_von": lauf.ausgefuehrt_von,
        "entschieden_von": lauf.entschieden_von,
        "grund": lauf.grund,
        "befunde": [s.fingerabdruck for s in saetze if s.lauf == lauf.id],
        "ausgabe": dict(lauf.ausgabe),
        "stand": kern.get("stand") or stand_der_aufgabe(a),
    }
    link = f"{settings.SC_BASIS_URL.rstrip('/')}/p/{a.projekt}/a/{a.id}/lauf/{lauf.nummer}"
    return kommentar.erzeugen(
        kopf=_kopf(lauf),
        daten=daten,
        lesbar=lesbar,
        ausgefuehrt=_ausgefuehrt(lauf),
        erwaehnung=_erwaehnung(zeile),
        link=link,
    )


# --- Hinweise (04 §5) --------------------------------------------------------------------------

_HINWEIS_KOPF = {
    "stand": "Stand der Aufgabe",
    "befund_entschieden": "Entscheidung zu einem Befund",
    "pausiert": "Aufgabe pausiert",
    "fortgesetzt": "Aufgabe fortgesetzt",
    "fortgesetzt_in": "Aufgabe fortgesetzt",
    "abgebrochen": "Aufgabe abgebrochen",
    "rundengrenze": "Rundengrenze entschieden",
    "folgeaufgabe_angelegt": "Folgeaufgabe angelegt",
    "zweig_vorbereitet": "Arbeitszweig vorbereitet",
    "kopf_geaendert": "Pull-Request geändert",
    "chatverlauf": "Chatverlauf",
    "lauf_wiederholt": "Lauf wird wiederholt",
}
# Wörtlich aus 04 §9, Zeile 2 der Tabelle (wie `forgejo.HINWEIS_ETIKETTEN`, `HINWEIS_BEENDET`).
HINWEIS_ISSUE_GESCHLOSSEN = (
    "Aufgabe pausiert, weil das Issue geschlossen wurde. "
    "Fortsetzen in Schwabencode öffnet es wieder."
)


def _chatverlauf(nachrichten: Sequence[Mapping[str, Any]]) -> str:
    bloecke = []
    for n in nachrichten:
        wer = _at(str(n.get("nutzer") or "")) or str(n.get("rolle", ""))
        zitat = "\n".join(f"> {z}" for z in str(n.get("text", "")).splitlines() or [""])
        bloecke.append(f"**{wer}:**\n{zitat}")
    text = "\n\n".join(bloecke)
    if len(text) > CHATVERLAUF_MAX:
        text = (
            kuerzen_geschwaerzt(text, CHATVERLAUF_MAX - len(kommentar.KUERZUNG) - 1).rstrip()
            + "\n"
            + kommentar.KUERZUNG
        )
    return text


def _entscheidung(zeile: Outbox, n: Mapping[str, Any]) -> str:
    """Der Entscheidungskommentar (03 Z.178): Befund mit Name, Wahl und Grund."""
    assert zeile.aufgabe is not None
    fp = str(n.get("fingerabdruck", ""))
    runde = (
        m.Befund.objects.filter(aufgabe=zeile.aufgabe, fingerabdruck=fp)
        .order_by("-runde")
        .values_list("runde", flat=True)
        .first()
    )
    von = str(n.get("von", ""))
    kopf = f"**Wahl:** {n.get('wahl', '')} · **Entschieden von:** {_at(von)}"
    if n.get("grund"):
        kopf += f" · **Grund:** {n['grund']}"
    if runde is None:
        return kopf
    saetze = _speicher(zeile).befunde(zeile.aufgabe.pk, runde)
    inhalt = next(s for s in saetze if s.fingerabdruck == fp)
    liste = kommentar.lesbar(
        "",
        {"befunde": [kern_befund.als_dict(inhalt.befund)]},
        {0: inhalt.status.value},
        gruende={0: str(n.get("grund", ""))},
        entschieden_von={0: von},
    )
    return f"{kopf}\n\n{liste}"


def hinweiskommentar(zeile: Outbox) -> str:
    n = zeile.nutzlast
    art = str(n["hinweis"])
    teile = [f"### {_HINWEIS_KOPF.get(art, art)}"]
    if art == "chatverlauf":
        teile.append(_chatverlauf(n.get("nachrichten", ())))
        daten: dict[str, Any] = {"hinweis": art}
    else:
        if art == "befund_entschieden":
            teile.append(_entscheidung(zeile, n))
        elif art == "pausiert" and n.get("grund") == PauseGrund.ISSUE_GESCHLOSSEN:
            teile = [HINWEIS_ISSUE_GESCHLOSSEN]  # 04 §9 Zeile 2: statt Kopf, Von und Grund
        else:
            zeile_von = f"**Von:** {_von(str(n['von']))}" if n.get("von") else ""
            grund = f"**Grund:** {n['grund']}" if n.get("grund") else ""
            teile.append(" · ".join(t for t in (zeile_von, grund) if t))
        daten = {k: n[k] for k in ("hinweis", "von", "grund", "stand", "wahl") if k in n}
        if "fingerabdruck" in n:
            daten["befunde"] = [n["fingerabdruck"]]
    teile.append(_erwaehnung(zeile))
    teile.append(kommentar.maschinenblock(daten))
    return "\n\n".join(t for t in teile if t)


# --- Issue (04 §4) -----------------------------------------------------------------------------


def _plan_bereich(zeile: m.Aufgabe, a: Aufgabe) -> str:
    if a.plan is None:
        inhalt = KEIN_PLAN
    else:
        freigabe = (
            m.Schrittlauf.objects.filter(
                aufgabe=zeile, schritt__in=_FREIGABEN, zustand="angenommen"
            )
            .select_related("entschieden_von")
            .order_by("-pk")
            .first()
        )
        wann = freigabe.beendet_am or freigabe.geaendert_am if freigabe is not None else None
        wer = (
            _at(freigabe.entschieden_von.username) if freigabe and freigabe.entschieden_von else ""
        )
        angaben = ", ".join(
            t
            for t in (
                f"freigegeben am {wann:%d.%m.%Y}" if wann else "",
                f"von {wer}" if wer else "",
                f"Runde {a.plan_runde}",
            )
            if t
        )
        inhalt = f"## Plan ({angaben})\n\n{kommentar.plan_als_markdown(a.plan)}".rstrip()
    return f"{forgejo.PLAN_ANFANG}\n{inhalt}\n{forgejo.PLAN_ENDE}"


def beschreibung(zeile: m.Aufgabe) -> str:
    """04 §4 ohne die erste Zeile: die Marke setzt der Versand davor (A429)."""
    a = DjangoSpeicher(zeile.projekt).aufgabe_lesen(zeile.pk)
    return f"\n## Ausgangslage\n\n{a.beschreibung}\n\n{_plan_bereich(zeile, a)}"


def _epic_text(epic: m.Epic, nutzlast: Mapping[str, Any]) -> str:
    punkte = [
        f"- [{'x' if u.zustand == 'abgeschlossen' else ' '}] "
        + (
            f"~~#{u.issue_nr} {u.titel}~~"
            if u.zustand == "abgebrochen"
            else f"#{u.issue_nr} {u.titel}"
        )
        for u in epic.aufgaben.filter(issue_nr__isnull=False).order_by("pk")
    ]
    text = str(nutzlast.get("beschreibung", ""))
    return "\n".join(["", text, "", _EPIC_ANFANG, *punkte, _EPIC_ENDE])


def _issue(zeile: Outbox) -> dict[str, Any]:
    n = zeile.nutzlast
    if zeile.epic is not None:
        titel = str(n.get("titel") or zeile.epic.titel)
        return {"titel": f"[Epic] {titel}", "text": _epic_text(zeile.epic, n), "etiketten": []}
    assert zeile.aufgabe is not None
    sp = _speicher(zeile)
    a = sp.aufgabe_lesen(zeile.aufgabe.pk)
    return {
        "titel": str(n.get("titel") or a.titel),
        "text": beschreibung(zeile.aufgabe),
        "etiketten": sorted(kommentar.soll_etiketten(a, sp.laeufe(a.id))),
    }
