# SPDX-License-Identifier: EUPL-1.2
"""K9b S2 (A821): Jede umgestellte Kürzstelle schwärzt vor dem Schnitt. Geprüft wird die
REIHENFOLGE schwärzen → kürzen, nicht das Muster (das prüft tests/kern/pruefungen/
test_geheimnisse.py). Aufbau in tests/hilfen/kuerzstellen.py: Ein harmloser Wert steht dicht
wiederholt im Text, so trifft jeder Schnitt einen; die Vorrichtung `harmlos_bekannt` gibt ihn der
einen Schwärzung des Kerns über `bekannt=` mit. Von keinem darf ein Rest übrig bleiben: Erst
gekürzt, wäre der angeschnittene Wert nicht mehr als bekannt zu erkennen. Die Gegenprobe
`mutante_liesse_rest(text, G)` zeigt je Grenze, dass „erst kürzen, dann schwärzen“
einen Rest ließe. Kein Testwert hat die Form eines Geheimnisses; nur die Zeile, die
`test_ssh_kontextwort_hinter_dem_schnitt` als Gegenprobe bildet, hat sie zur Laufzeit (A831)."""

from collections.abc import Iterable

import pytest

from schwabencode_kern import kette, kommentar, paket, ssh
from schwabencode_kern.befund import Pruefung, aus_behauptung, pruefung_ausfuehren
from schwabencode_kern.messung.auslesen import befunde_lesen
from schwabencode_kern.pruefungen import geheimnisse
from schwabencode_kern.pruefungen.diff import ZEILENGRENZE
from schwabencode_kern.pruefungen.ergebnis import treffer
from tests.hilfen.kuerzstellen import (  # noqa: F401 (Fixtures)
    _ECHT,
    DICHT,
    HARMLOS,
    _rest,
    harmlos_bekannt,
    mutante_liesse_rest,
)

pytestmark = pytest.mark.usefixtures("harmlos_bekannt")

# Grenzen auf der Periode des Werts (16): 2000 und 80. Um 7 Zeichen versetzt, fällt der Schnitt
# mitten in einen Wert, sonst bliebe die Mutante „erst kürzen, dann schwärzen“ grün.
VERSETZT = "xxxxxxx" + DICHT


def test_wert_ist_harmlos_und_nur_ueber_bekannt_geschwaerzt() -> None:
    """Sonde: Ohne `bekannt` bleibt der Wert stehen, mit der Vorrichtung wird er geschwärzt."""
    assert _ECHT(HARMLOS) == HARMLOS
    assert geheimnisse.kuerzen_geschwaerzt(HARMLOS, 100) == geheimnisse.GESCHWAERZT


def test_ergebnis_treffer() -> None:
    assert mutante_liesse_rest(VERSETZT, ZEILENGRENZE)
    assert not _rest(treffer("d", 1, VERSETZT, "r").text)


def test_kommentar_kuerzen() -> None:
    grenze = kommentar.MAX_LESBAR - len(kommentar.KUERZUNG) - 1
    assert mutante_liesse_rest(DICHT, grenze)
    text = kommentar._kuerzen(DICHT)
    assert not _rest(text) and text.endswith(kommentar.KUERZUNG)


def test_befund_titel_aus_behauptung() -> None:
    assert mutante_liesse_rest(DICHT, 120)
    ergebnis = aus_behauptung(DICHT, None, "trifft_nicht_zu", "Plan")
    assert ergebnis is not None
    assert not _rest(ergebnis[0].titel)


def test_auslesen_stichwort() -> None:
    assert mutante_liesse_rest(VERSETZT, 80)
    [befund], _ = befunde_lesen(f"- [CONFIRMED] src/a.py:3 {VERSETZT}")
    assert not _rest(befund["stichwort"])


# A885: Seit `schwaerzen` auch Bruchstücke ab 12 Zeichen erfasst, ließe „erst kürzen“ nur dann
# einen Rest, wenn die Grenze weniger als 12 Zeichen eines Werts abschneidet. Der Versatz legt
# den Schnitt von `_kuerzen` dorthin (gemessen: ohne Versatz blieben 13 Zeichen).
VERSETZT = "x" * 5 + DICHT


def test_paket_kuerzen() -> None:
    text, gekuerzt = paket._kuerzen(VERSETZT, 5000)
    assert gekuerzt and len(text) <= 5000 and not _rest(text)
    assert text.endswith(f" von {len(VERSETZT)} Zeichen gezeigt]")  # Länge der Quelle
    gezeigt = int(text.rsplit("[gekürzt: ", 1)[1].split(" ", 1)[0])
    assert mutante_liesse_rest(VERSETZT, gezeigt)


def test_befund_liste_schwaerzt_jedes_element() -> None:
    """Leitstand zu A821 (a): Die Stelle, an der jedes Element vorher geschwärzt wird."""

    class Dateien:
        def finde(self, muster: str) -> list[str]:
            return [f"a{HARMLOS}.py"]

        def lies(self, pfad: str) -> str | None:
            return f"zeile {HARMLOS} treffer\n"

    vorhanden = pruefung_ausfuehren(Pruefung("datei_vorhanden", "a*.py", "", None), Dateien())
    zeilen = pruefung_ausfuehren(Pruefung("muster_vorhanden", "a*.py", "treffer", None), Dateien())
    assert vorhanden.treffer and zeilen.treffer
    assert not any(_rest(t) for t in (*vorhanden.treffer, *zeilen.treffer))


def test_zweigname_ohne_bekannten_wert() -> None:
    """Leitstand zu A821 (d): Ein Titel mit bekanntem Wert ergibt einen Zweignamen ohne ihn."""
    wert = "wertzumtest0815"
    name = kette.zweigname(7, f"Fehler {wert} im Abgleich", bekannt=(wert,))
    assert wert not in name and "0815" not in name
    assert name == "schwabencode/7-fehler-geschwaerzt-im-abgleich"


def test_kurztitel_schwaerzt_vor_dem_schnitt() -> None:
    """Kalt-Review t2-2: Ein Wert über die Grenze des Kurztitels hinweg bleibt nicht als Rest."""
    titel = "a" * 35 + " " + HARMLOS
    assert mutante_liesse_rest(titel, kette.KURZTITEL_MAX)
    assert not _rest(kette.kurztitel(titel))


def test_kurztitel_ohne_geheimnis_wie_nach_02() -> None:
    """Die Form ändert sich nur, wenn ein Geheimnis im Titel steht (02 Z.156, A92)."""
    import re

    def alt(titel: str) -> str:
        klein = titel.lower().translate(kette._UMLAUTE)
        return re.sub(r"[^a-z0-9]+", "-", klein)[: kette.KURZTITEL_MAX].strip("-")

    for titel in (
        "Login reparieren",
        "Über Größe — Maßnahmen für äöü ÄÖÜ ß und noch viel mehr Text hinten dran",
        "  --Rand--  ",
        "a" * 39 + "  b",
        "",
    ):
        assert kette.kurztitel(titel) == alt(titel)
    assert not _rest(kette.kurztitel(f"x {HARMLOS} y"))
    # Kalt-Review Commit 2: Ein Slug kann einem Muster gleichen, das im Titel nicht steht.
    for titel in (
        "Fehler beim PyPI Upload für große Pakete mit vielen Dateien im Wheel",
        "GLPAT Token im Abgleich",
        "xoxb Bot meldet nichts",
        "SK Proj Schalter",
    ):
        assert kette.kurztitel(titel) == alt(titel)


def test_ssh_geheimnis_an_der_puffergrenze() -> None:
    """Leitstand zu A821 (b): Ein Geheimnis genau an der Puffergrenze bleibt nicht als Präfix."""
    g = ssh.AUSGABE_GRENZE
    for vorne in (5, 9, len(HARMLOS)):  # vorne - 1 Zeichen des Werts vor dem Schnitt
        roh = b"a" * (g - vorne) + b" " + HARMLOS.encode() + b" weiter"
        assert _rest(roh[:g].decode())
        assert not _rest(ssh._ausgabe_text(roh))
    bekannt = "tokwertzumtest4711"
    roh = b"b " * ((g - 6) // 2) + bekannt.encode() + b" rest"
    assert bekannt[:6] in roh[:g].decode()
    assert "tokwer" not in ssh._ausgabe_text(roh)


def test_ssh_pem_ohne_ende_faellt_weg() -> None:
    """Die Prüfung in ssh.py (`text.rfind("-----BEGIN")`) gilt jedem Block ohne Ende, nicht nur
    Schlüsseln. Ein Kopf ohne Schlüsselform belegt sie; der Rumpf ist der harmlose Wert."""
    g = ssh.AUSGABE_GRENZE
    roh = b"vorher\n-----BEGIN DATEN-----\n" + (HARMLOS + "\n").encode() * (g // 16 + 10)
    assert _rest(roh[:g].decode())
    text = ssh._ausgabe_text(roh)
    assert "BEGIN" not in text and not _rest(text) and text.startswith("vorher\n")


def test_ssh_ausgabe_ohne_leerzeichen_verliert_nur_das_ende() -> None:
    g = ssh.AUSGABE_GRENZE
    text = ssh._ausgabe_text(b"x" * (g + 10))
    assert text.startswith("x" * (g - ssh._ANGESCHNITTEN_MAX))
    assert len(text) < g - ssh._ANGESCHNITTEN_MAX + 100


def test_ssh_geheimnis_am_ersatzschnitt_ohne_trenner() -> None:
    """Kalt-Review Commit 2: Ohne Trenner in Reichweite wird vor dem Ersatzschnitt geschwärzt."""
    g = ssh.AUSGABE_GRENZE
    vorne = b"x" * (g - ssh._ANGESCHNITTEN_MAX - 15)
    roh = vorne + b"," + HARMLOS.encode() + b"x" * (g + 10 - len(vorne) - 1 - len(HARMLOS))
    assert _rest(roh[: g - ssh._ANGESCHNITTEN_MAX].decode())
    assert not _rest(ssh._ausgabe_text(roh))


def test_ssh_ersatzschnitt_nach_starkem_schwaerzen() -> None:
    """Kalt-Review t2-2: Verkürzt das Schwärzen den Text um mehr als `_ANGESCHNITTEN_MAX`, fällt
    das angeschnittene Wort trotzdem weg. Die Grenze kommt aus dem geschwärzten Text."""
    g = ssh.AUSGABE_GRENZE
    vorne = DICHT.encode()  # 3000 Werte, je 3 Zeichen kürzer nach dem Schwärzen
    roh = vorne + b"x" * (g - len(vorne) - 8) + HARMLOS.encode() + b" weiter"
    assert len(_ECHT(vorne.decode(), bekannt=(HARMLOS,))) <= len(vorne) - ssh._ANGESCHNITTEN_MAX
    t = roh[:g].decode()  # Gegenprobe: die alte Grenze (aus der Länge vor dem Schwärzen)
    assert _rest(geheimnisse.kuerzen_geschwaerzt(t, len(t) - ssh._ANGESCHNITTEN_MAX))
    assert not _rest(ssh._ausgabe_text(roh))


HINWEIS = "\n[Ausgabe nach 1 MB abgeschnitten]"


def _bis_ans_ende(text: str, *, bekannt: Iterable[str] = ()) -> str:
    """Sonde: schwärzt ab dem harmlosen Wert alles bis zum Ende, wie ein Muster ohne Ende."""
    ab = text.find(HARMLOS)
    return text if ab == -1 else text[:ab] + geheimnisse.GESCHWAERZT


def test_ssh_ersatzschnitt_behaelt_den_text_davor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Kalt-Review t2-2, Runde 2 und 3 (F1), A831: Reicht eine Schwärzung bis ans Ende, bleiben die
    ganzen Zeilen davor stehen, genau sie; von der letzten Zeile bleibt nichts. Anschlusstest über
    die Sonde `_bis_ans_ende`."""
    monkeypatch.setattr(ssh, "schwaerzen", _bis_ans_ende)
    g = ssh.AUSGABE_GRENZE
    roh = b"vorher\n" + HARMLOS.encode() + b"x" * g  # die letzte Zeile reicht über den Schnitt
    assert ssh._ausgabe_text(roh) == "vorher" + HINWEIS


def test_ssh_ersatzschnitt_mit_treffer_ueber_die_zeilengrenze(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Kalt-Review t2-2, Runde 3 (F1, Test B): Ein Treffer, der über die Zeilengrenze in die
    letzte Zeile reicht und bis ans Ende geht. Der Boden ist das gemeinsame Präfix, nicht die Länge
    der geschwärzten Zeilen davor: Sonst blieben Zeichen vor dem Treffer und ein Stück der
    Schwärzung stehen."""

    def ueber_die_zeile(text: str, *, bekannt: Iterable[str] = ()) -> str:
        ab = text.find("harmlos\n")
        return text if ab == -1 else text[:ab] + geheimnisse.GESCHWAERZT

    monkeypatch.setattr(ssh, "schwaerzen", ueber_die_zeile)
    monkeypatch.setattr(geheimnisse, "schwaerzen", ueber_die_zeile)
    roh = b"anfang harmlos\n" + b"x" * ssh.AUSGABE_GRENZE
    assert ssh._ausgabe_text(roh) == "anfang " + HINWEIS


def test_ssh_hinweis_auch_wenn_nichts_bleibt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Leitstand 14.12. (Auflage 2 zu A831): Verwirft der Rückfallweg alles, steht trotzdem der
    Hinweis da. Eine abgeschnittene Ausgabe ist nie leer ohne ihn."""
    monkeypatch.setattr(ssh, "schwaerzen", _bis_ans_ende)
    roh = HARMLOS.encode() + b"x" * ssh.AUSGABE_GRENZE
    assert ssh._ausgabe_text(roh) == HINWEIS


# Zahlenfolge in der Form einer Commit-Kennung (40 Hexzeichen); ohne Kontextwort in derselben
# Zeile ist sie kein Geheimnis (Regel forgejo_token, zeile_braucht).
HEX40 = "0123456789abcdef0123456789abcdef01234567"


@pytest.mark.parametrize("zwischen", ["", "\rfortschritt "], ids=["nur_lf", "mit_cr"])
def test_ssh_kontextwort_hinter_dem_schnitt(zwischen: str) -> None:
    """A831, Pflichttest (1): 40 Hexzeichen vor dem Schnitt, das Kontextwort der Regel dahinter.
    Ganz gelesen wäre die Zeile geschwärzt, angeschnitten nicht; darum fällt die Zeile weg. Ein
    Wagenrücklauf (Fortschrittsanzeige) beendet keine Zeile der Schwärzung (Runde 4, B3 d)."""
    kopf = ("\nstand " + HEX40 + " " + zwischen).encode()
    vorne = b"y" * (ssh.AUSGABE_GRENZE - len(kopf))
    hinten = b"token abgelaufen\n"
    zeile = (kopf + hinten).decode().strip()
    assert HEX40 not in _ECHT(zeile) and HEX40 in _ECHT(kopf.decode())  # Gegenprobe: Kontext
    text = ssh._ausgabe_text(vorne + kopf + hinten)
    assert HEX40 not in text
    assert text == vorne.decode() + HINWEIS


def test_ssh_wert_mit_sonderzeichen_ueber_den_schnitt() -> None:
    """A831, Pflichttest (2), Kalt-Review t2-2 Runde 3 (P1): Ein Wert mit !#$& reicht über den
    Schnitt. Eine Liste von Wortzeichen trennte am Sonderzeichen; kein Präfix darf bleiben."""
    wert = "ab!#$&cd!#$&ef4711"  # harmlos, kein Muster
    kopf = ("\nwert " + wert[:10]).encode()
    vorne = b"y" * (ssh.AUSGABE_GRENZE - len(kopf))
    text = ssh._ausgabe_text(vorne + kopf + (wert[10:] + " weiter\n").encode())
    assert not any(wert[:k] in text for k in range(4, len(wert) + 1))
    assert text == vorne.decode() + HINWEIS


@pytest.mark.parametrize(
    "anfang",
    [b"", b"kopf\n", b"y" * (ssh.AUSGABE_GRENZE - ssh._ANGESCHNITTEN_MAX - 2) + b"\n"],
    ids=["ohne", "weit_vorn", "knapp_ausser_reichweite"],
)
def test_ssh_ohne_umbruch_in_reichweite(anfang: bytes) -> None:
    """A831, Pflichttest (3): Kein Umbruch in den letzten `_ANGESCHNITTEN_MAX` Zeichen, auch wenn
    Leerzeichen Wörter trennen. Rückfallweg: erst schwärzen, dann kürzen; die Ausgabe ist nicht
    leer. Ein Umbruch weit vorn ändert daran nichts (Reichweite)."""
    g = ssh.AUSGABE_GRENZE
    roh = anfang + b"wort " * (g // 5 + 10)
    text = ssh._ausgabe_text(roh)
    assert text == roh[: g - ssh._ANGESCHNITTEN_MAX].decode() + HINWEIS
    assert len(text) > len(anfang) + len(HINWEIS)


def test_ssh_ersatzschnitt_behaelt_geschwaerzte_zeilen_davor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Kalt-Review t2-2 Runde 4 (B4 b): Auch Zeilen davor, in denen geschwärzt wurde, bleiben ganz
    stehen. Der Boden kommt aus den GESCHWÄRZTEN Zeilen davor, nicht aus den rohen."""

    def zwei_treffer(text: str, *, bekannt: Iterable[str] = ()) -> str:
        text = text.replace(HARMLOS, geheimnisse.GESCHWAERZT)
        ab = text.find("bisansende")
        return text if ab == -1 else text[:ab] + geheimnisse.GESCHWAERZT

    monkeypatch.setattr(ssh, "schwaerzen", zwei_treffer)
    monkeypatch.setattr(geheimnisse, "schwaerzen", zwei_treffer)
    roh = b"vorher " + HARMLOS.encode() + b" ende\nzweite\nbisansende" + b"x" * ssh.AUSGABE_GRENZE
    text = ssh._ausgabe_text(roh)
    assert text == "vorher " + geheimnisse.GESCHWAERZT + " ende\nzweite" + HINWEIS


def test_ssh_pem_ohne_ende_nach_vollstaendigem_block() -> None:
    """Runde 4 (B3 a): Ein vollständiger Block davor schützt den zweiten ohne Ende nicht."""
    ganz = "-----BEGIN DATEN-----\neins\n-----END DATEN-----\n"
    rumpf = (HARMLOS + "\n").encode() * (ssh.AUSGABE_GRENZE // 16 + 10)
    text = ssh._ausgabe_text((ganz + "-----BEGIN DATEN-----\n").encode() + rumpf)
    assert text == ganz + HINWEIS


def test_ssh_pem_ohne_ende_am_anfang() -> None:
    """Runde 4 (B3 b): Beginnt die Ausgabe mit einem Block ohne Ende, bleibt nur der Hinweis."""
    rumpf = (HARMLOS + "\n").encode() * (ssh.AUSGABE_GRENZE // 16 + 10)
    assert ssh._ausgabe_text(b"-----BEGIN DATEN-----\n" + rumpf) == HINWEIS


def test_ssh_pem_ohne_ende_im_rueckfallweg() -> None:
    """Runde 4 (B3 c): Die PEM-Regel gilt auch im Rückfallweg, etwa für einen Block in JSON mit
    maskierten Umbrüchen in einer einzigen langen Zeile."""
    rumpf = b"rumpfzeile\\n" * (ssh.AUSGABE_GRENZE // 12 + 10)
    text = ssh._ausgabe_text(b'{"k":"-----BEGIN DATEN-----\\n' + rumpf)
    assert text == '{"k":"' + HINWEIS


def test_ssh_genau_an_der_grenze_bleibt_unveraendert() -> None:
    """Runde 4 (B4 c): Genau `AUSGABE_GRENZE` Bytes sind nicht abgeschnitten."""
    roh = b"a\n" * (ssh.AUSGABE_GRENZE // 2)
    assert len(roh) == ssh.AUSGABE_GRENZE
    assert ssh._ausgabe_text(roh) == roh.decode()


def test_ssh_kurze_ausgabe_bleibt_unveraendert() -> None:
    assert ssh._ausgabe_text(b"kurz und gut") == "kurz und gut"
