"""Paket-Quellen immer schwärzen (01 §8, K9b, A832): Jede Quelle wird vor Budget und Kürzung
geschwärzt, gleich wie lang, mit den bekannten Werten und, auch ohne sie, nach den Mustern.
Kein Testwert hat die Form eines Geheimnisses; `HARMLOS` wird nur über `bekannt=` geschwärzt."""

from collections.abc import Iterable, Sequence

import pytest

from schwabencode_kern import paket
from schwabencode_kern.definition import Budget, Definition, Frage, LaufGrenzen, PaketQuelle
from schwabencode_kern.paket import Profil
from schwabencode_kern.pruefungen import geheimnisse
from tests.hilfen.kuerzstellen import HARMLOS, MIT_NUL

PROFIL = Profil(eingabe_budget=1000, zeichen_je_token=4.0)
GESCHWAERZT = geheimnisse.GESCHWAERZT
UEBERLAEUFE = ("kuerzen", "teilen")


def _d(
    quellen: Sequence[PaketQuelle], *, ueberlauf: str = "kuerzen", eingabe_token: int = 0
) -> Definition:
    return Definition(
        kennung="x",
        version=1,
        titel="X",
        ausfuehrer=frozenset({"ki"}),
        vorgabe_ausfuehrer="ki",
        lauf=LaufGrenzen(60, 1, 2),
        prompt="Prompt",
        schema={},
        hash="sha256:0",
        quelle="anwendung",
        ueberlauf=ueberlauf,
        budget=Budget(eingabe_token, 0),
        paket=tuple(quellen),
    )


def _json(pakete: Iterable[paket.Paket]) -> str:
    return "".join(p.als_json() for p in pakete)


def _texte(pakete: Iterable[paket.Paket]) -> list[str]:
    return [q.text for p in pakete for q in p.quellen]


# ------------------------------------------------------------------------- Pflichttest


@pytest.mark.parametrize("ueberlauf", UEBERLAEUFE)
def test_kurze_quelle_wird_mit_bekannt_geschwaerzt(ueberlauf: str) -> None:
    """Die Quelle liegt weit unter jeder Grenze, wird also nicht gekürzt, und trotzdem steht der
    bekannte Wert nicht im Paket. Vor A832 schwärzte nur die Kürzung."""
    d = _d([PaketQuelle("plan", pflicht=True), PaketQuelle("diff")], ueberlauf=ueberlauf)
    roh: dict[str, str | Sequence[str]] = {
        "plan": f"vorher {HARMLOS} nachher",
        "diff": ["erstes Stück", f"zweites {HARMLOS} Stück"],
    }
    zeichen = len(roh["plan"]) + sum(len(s) for s in roh["diff"])
    assert zeichen * 10 < paket._grenze_zeichen(d, PROFIL, "")  # weit unter der Grenze
    pakete = paket.zusammenstellen(d, PROFIL, roh, bekannt=(HARMLOS,))
    assert not any(p.gekuerzt for p in pakete)
    assert HARMLOS not in _json(pakete)
    assert sum(t.count(GESCHWAERZT) for t in _texte(pakete)) == 2


def test_quelle_nur_in_der_frage_wird_geschwaerzt() -> None:
    """Die Quellenliste einer Frage ersetzt die der Definition (`_quellenliste`)."""
    d = _d([PaketQuelle("plan")])
    frage = Frage("f1", "Frage", (PaketQuelle("antwort:f0", pflicht=True),), ())
    roh = {"plan": "Plan", "antwort:f0": f'{{"x": "{HARMLOS}"}}'}
    pakete = paket.zusammenstellen(d, PROFIL, roh, frage, bekannt=(HARMLOS,))
    assert [q.name for p in pakete for q in p.quellen] == ["antwort:f0"]
    assert HARMLOS not in _json(pakete)


def test_nul_faellt_vor_dem_schwaerzen_weg() -> None:
    """Ein NUL im Wert trennt ihn beim Schwärzen; fiele es erst beim Speichern weg, stünde der
    Wert danach wieder ganz da (bruecke speichert `_ohne_nul(eingabe)`)."""
    d = _d([PaketQuelle("plan", pflicht=True)])
    pakete = paket.zusammenstellen(d, PROFIL, {"plan": f"a {MIT_NUL} b"}, bekannt=(HARMLOS,))
    assert _texte(pakete) == [f"a {GESCHWAERZT} b"]


def test_bekannter_wert_unter_der_mindestlaenge_bleibt_stehen() -> None:
    """Platzhalter-Schlüssel lokaler KI („ollama“, „x“) schwärzten sonst jede Quelle mit."""
    d = _d([PaketQuelle("plan", pflicht=True)])
    text = f"vorher {HARMLOS} nachher"
    kurz = HARMLOS[: geheimnisse.BEKANNT_MIN - 1]
    genau = HARMLOS[: geheimnisse.BEKANNT_MIN]
    assert _texte(paket.zusammenstellen(d, PROFIL, {"plan": text}, bekannt=(kurz,))) == [text]
    [ergebnis] = _texte(paket.zusammenstellen(d, PROFIL, {"plan": text}, bekannt=(genau,)))
    assert genau not in ergebnis and GESCHWAERZT in ergebnis


def test_bekannt_als_str_ist_ein_fehler() -> None:
    with pytest.raises(TypeError):
        paket.zusammenstellen(_d([PaketQuelle("plan")]), PROFIL, {"plan": "x"}, bekannt=HARMLOS)


# ------------------------------------------------------------- Untergrenze (Anschlusstest)


@pytest.mark.parametrize("ueberlauf", UEBERLAEUFE)
def test_jede_quelle_laeuft_durch_die_schwaerzung_auch_ohne_bekannt(
    ueberlauf: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Leitstand: Die Muster laufen auf JEDE Quelle, gleich wie `bekannt` ausgeht. Die Sonde
    ersetzt die Schwärzung im paket-Modul, zeichnet auf und markiert ihr Ergebnis; ins Paket
    kommt nur, was durch sie lief. Eine Folge geht in beiden Überlaufarten Stück für Stück
    hindurch: Ein Schlüsselkopf ohne Ende schwärzt bis zum Textende und nähme sonst alle späteren
    Stücke mit (Kalt-Review Runde 6)."""
    aufrufe: list[tuple[str, tuple[str, ...]]] = []

    def sonde(text: str, *, bekannt: Iterable[str] = ()) -> str:
        aufrufe.append((text, tuple(bekannt)))
        return f"<{text}>"

    monkeypatch.setattr(paket, "schwaerzen", sonde)
    d = _d(
        [PaketQuelle("plan", pflicht=True), PaketQuelle("diff"), PaketQuelle("fehlt")],
        ueberlauf=ueberlauf,
    )
    roh: dict[str, str | Sequence[str]] = {"plan": "kurz", "diff": ["eins", "zwei"]}
    pakete = paket.zusammenstellen(d, PROFIL, roh)

    folge = ["eins", "zwei"]
    assert aufrufe == [(t, ()) for t in ["kurz", *folge]]
    gesehen = "\n\n".join(_texte(pakete))
    assert all(f"<{t}>" in gesehen for t in ["kurz", *folge])


# ------------------------------------------------------------------ Vermerk: Länge der Quelle


def _wiederholt(wert: str, zeichen: int) -> str:
    return (wert + " ") * (zeichen // (len(wert) + 1) + 1)


def _vermerk_von(text: str) -> int:
    return int(text.rsplit(" von ", 1)[1].split(" ", 1)[0])


def test_vermerk_beim_deckel_nennt_die_laenge_vor_dem_schwaerzen() -> None:
    deckel = 50
    d = _d([PaketQuelle("plan", pflicht=True, max_token=deckel)])
    text = _wiederholt(HARMLOS, 3 * deckel * int(PROFIL.zeichen_je_token))
    [q] = [
        q
        for p in paket.zusammenstellen(d, PROFIL, {"plan": text}, bekannt=(HARMLOS,))
        for q in p.quellen
    ]
    assert q.gekuerzt and _vermerk_von(q.text) == len(text)


def test_vermerk_beim_einpassen_nennt_die_laenge_vor_dem_schwaerzen() -> None:
    d = _d([PaketQuelle("plan", pflicht=True)], eingabe_token=100)
    text = _wiederholt(HARMLOS, 3 * paket._grenze_zeichen(d, PROFIL, ""))
    [q] = [
        q
        for p in paket.zusammenstellen(d, PROFIL, {"plan": text}, bekannt=(HARMLOS,))
        for q in p.quellen
    ]
    assert q.gekuerzt and _vermerk_von(q.text) == len(text)


def test_vermerk_beim_stueck_einer_gruppe_nennt_die_laenge_vor_dem_schwaerzen() -> None:
    d = _d([PaketQuelle("diff", pflicht=True)], ueberlauf="teilen", eingabe_token=100)
    stueck = _wiederholt(HARMLOS, 3 * paket._grenze_zeichen(d, PROFIL, ""))
    pakete = paket.zusammenstellen(d, PROFIL, {"diff": ["klein", stueck]}, bekannt=(HARMLOS,))
    gekuerzt = [q for p in pakete for q in p.quellen if q.gekuerzt]
    assert len(gekuerzt) == 1 and _vermerk_von(gekuerzt[0].text) == len(stueck)


def test_vermerk_nennt_nie_weniger_als_gezeigt() -> None:
    """Ein bekannter Wert unter 12 Zeichen wird beim Schwärzen länger; dann nennt der Vermerk die
    geschwärzte Länge, sonst zeigte er mehr Zeichen, als die Quelle „von“ hätte."""
    wert = HARMLOS[: geheimnisse.BEKANNT_MIN]
    assert len(wert) < len(GESCHWAERZT)
    deckel = 50
    d = _d([PaketQuelle("plan", pflicht=True, max_token=deckel)])
    text = _wiederholt(wert, 3 * deckel * int(PROFIL.zeichen_je_token))
    [q] = [
        q
        for p in paket.zusammenstellen(d, PROFIL, {"plan": text}, bekannt=(wert,))
        for q in p.quellen
    ]
    gezeigt = int(q.text.rsplit("[gekürzt: ", 1)[1].split(" ", 1)[0])
    assert q.gekuerzt and _vermerk_von(q.text) > len(text) and gezeigt <= _vermerk_von(q.text)


def test_vermerk_einer_folge_nennt_die_zusammengefuegte_laenge_vor_dem_schwaerzen() -> None:
    """Bei `kuerzen` wird eine Folge mit Trennern zusammengefügt; der Vermerk nennt die Länge
    dieses Texts vor dem Schwärzen, nicht die eines Stücks."""
    deckel = 50
    d = _d([PaketQuelle("diff", pflicht=True, max_token=deckel)])
    stueck = _wiederholt(HARMLOS, 2 * deckel * int(PROFIL.zeichen_je_token))
    folge = [stueck, stueck]
    pakete = paket.zusammenstellen(d, PROFIL, {"diff": folge}, bekannt=(HARMLOS,))
    [q] = [q for p in pakete for q in p.quellen]
    assert q.gekuerzt and _vermerk_von(q.text) == len("\n\n".join(folge))


def test_mit_nul_ist_harmlos_mit_nul() -> None:
    """Wächter: Ändert sich `HARMLOS`, prüften die NUL-Tests sonst still nichts mehr."""
    assert "\x00" in MIT_NUL and MIT_NUL.replace("\x00", "") == HARMLOS
