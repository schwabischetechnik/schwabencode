# SPDX-License-Identifier: EUPL-1.2
"""K9b S2a C2 (A841, A850, A851, A852, A861): `ausgang_pruefen` und die Kernbausteine der
Ausgangsschicht. Noch ruft kein Ausgang sie auf.

Nur harmlose Testwerte aus tests/hilfen/kuerzstellen.py und harmlose Verkettungen. Kein Wert hat
die Form eines Geheimnisses. Den Rahmen liefert der vorhandene Prüfkörper `SCHLUESSEL_TEXT`.
"""

import base64
import functools
import itertools
import json
import pickle
import re
import string
import traceback
from collections.abc import Callable, Iterable, Iterator
from typing import Any
from urllib.parse import quote, quote_plus, unquote

import pytest
from hypothesis import assume, event, example, given, reject
from hypothesis import strategies as st
from hypothesis.errors import UnsatisfiedAssumption

from schwabencode_kern import kommentar
from schwabencode_kern.pruefungen import geheimnisse
from schwabencode_kern.pruefungen.geheimnisse import (
    GESCHWAERZT,
    AusgangGesperrt,
    ausgang_pruefen,
    nutzbar,
    schwaerzen,
    schwaerzen_und_pruefen,
    wert_schwaerzen,
)
from tests.hilfen.kuerzstellen import HARMLOS, HARMLOS2, KURZ_BINDE, KURZ_PFAD, SCHLUESSEL_TEXT

K = 12  # A850, hier unabhängig vom Kern festgehalten: Mk5 (k = 13) wird so rot
MASKE = "\\u002d"  # sechs Zeichen, so maskiert `kommentar` Bindestrichfolgen

# Zeichen, an denen sich die Formen unterscheiden. Ohne Großbuchstaben, so entsteht kein Kopf.
ZEICHEN = 'abcxyz0189 /+-_.~ä"\\%\n'
WERTE = st.text(alphabet=ZEICHEN, min_size=K, max_size=30)
WERTE_KURZ = st.text(alphabet=ZEICHEN, min_size=8, max_size=K - 1)  # Codex 1
# Füllzeichen, die in keiner Form eines Werts aus ZEICHEN vorkommen (geprüft in `_fuell`), auch
# in keiner Base64-Form: keine lateinischen Buchstaben.
FREMD = "ΩΨΦΣΠΛΔΓЖЯЮ"


def _formen(w: str) -> set[str]:
    """Die Formen aus der Vorgabe (A703), unabhängig vom Kern mit urllib gebildet."""
    basis = [
        w,
        json.dumps(w)[1:-1],
        json.dumps(w, ensure_ascii=False)[1:-1],
        quote(w, safe=""),
        quote(w),
        quote_plus(w),
    ]
    basis += [_klein(b) for b in basis[3:]]  # Codex C2d 4: kleine Hexziffern
    return {*basis, *(b.replace("/", "\\/") for b in basis), *_base64_formen(w)}


def _klein(prozent: str) -> str:
    return re.sub("%[0-9A-F]{2}", lambda m: m.group().lower(), prozent)


def _base64_formen(w: str) -> set[str]:
    """Leitstand (b): Base64 Standard und URL-safe, Versatz 0, 1 und 2, unabhängig vom Kern
    gebildet. Sicher ist ein Zeichen, das mit lauter Null- und mit lauter Eins-Bits davor und
    dahinter gleich bleibt: seine 6 Bit stammen ganz aus dem Wert."""
    v = w.encode("utf-8")
    formen = set()
    for kodierer in (base64.b64encode, base64.urlsafe_b64encode):
        for versatz in range(3):
            hinten = 3 - (versatz + len(v)) % 3  # ohne `=`: die Länge wird ein Vielfaches von 3
            a = kodierer(b"\x00" * versatz + v + b"\x00" * hinten).decode()
            b = kodierer(b"\xff" * versatz + v + b"\xff" * hinten).decode()
            sicher = "".join(x for x, y in zip(a, b, strict=True) if x == y)
            if sicher:
                formen.add(sicher)
        formen.add(kodierer(v).decode())  # Codex C2d 1: eigenständig, mit Schluss und Padding
    return formen


@functools.lru_cache(maxsize=256)
def _randfenster(w: str) -> frozenset[str]:
    """Codex C2d 1, unabhängig vom Kern: alle K-Fenster eines Base64-Stroms um den Wert, deren
    Zeichen je mindestens ein Bit des Werts tragen. Die Bytes davor und dahinter laufen durch alle
    Muster ihrer vier angrenzenden Bit, das letzte davor bzw. erste dahinter."""
    v = w.encode("utf-8")
    fenster: set[str] = set()
    for kodierer in (base64.b64encode, base64.urlsafe_b64encode):
        for versatz in range(3):
            von, bis = 8 * versatz // 6, -(-8 * (versatz + len(v)) // 6)
            for x in range(16):
                vor = (b"\x00" * versatz + bytes([x]))[-versatz:] if versatz else b""
                for y in range(0, 256, 16):
                    strom = kodierer(vor + v + bytes([y]) + b"\x00\x00").decode()
                    fenster.update(_stuecke(strom[von:bis]))
                # Codex C2d-Nachtrag 2: Der Strom endet direkt nach dem Wert, mit Padding.
                fenster.update(_stuecke(kodierer(vor + v).decode()[von:]))
    return frozenset(fenster)


_B64 = frozenset(string.ascii_letters + string.digits + "+/_-")
_UMBRUECHE = ("\r\n", "\n", "\\r\\n", "\\n")


def _lesart(text: str, praefix_weg: bool) -> str:
    """Leitstand 14.12. zu C2e und 15.12. zu C2f, unabhängig vom Kern (dort ein Regex-Durchlauf):
    Zeichen für Zeichen. Eine Falte ist ein Umbruch nach einem Base64-Zeichen, danach ein
    Zeilenpräfix `+`/`-` (nur mit `praefix_weg`), Leerzeichen, Tabs und `>`, danach ein
    Base64-Zeichen, `=` oder `\\/`. Ohne `praefix_weg` bleibt das `+`/`-` als Datenzeichen.
    `\\/` wird `/`, zuletzt `%XX` klein. Kein Blick auf andere Zeilen (A1040)."""
    aus: list[str] = []
    i = 0

    def weiter(k: int) -> int | None:
        while k < len(text) and text[k] in " \t>":
            k += 1
        ok = k < len(text) and (text[k] in _B64 | {"="} or text.startswith("\\/", k))
        return k if ok else None

    while i < len(text):
        umbruch = next((u for u in _UMBRUECHE if text.startswith(u, i)), None)
        maske = i >= 2 and text[i - 2] == "\\" and text[i - 1].isascii() and text[i - 1].isalnum()
        if umbruch and i and text[i - 1] in _B64 and not maske:
            j = i + len(umbruch)
            p = praefix_weg and j < len(text) and text[j] in "+-"
            k = weiter(j + 1) if p else None
            if k is None:
                k = weiter(j)
            if k is not None:
                i = k
                continue
        if text.startswith("\\/", i):
            aus.append("/")
            i += 2
            continue
        aus.append(text[i])
        i += 1
    return re.sub("%[0-9A-Fa-f]{2}", lambda m: m.group().lower(), "".join(aus))


def _lesart_c2e(text: str) -> str:
    """Die Normalform von C2e (A991), seit C2f die dritte Lesart (A1048): Das `+`/`-` fällt nur
    weg, wenn die vorige Zeile (nach `\n`, `\\n` oder `"`) mit demselben Zeichen beginnt."""
    aus: list[str] = []
    i = zeilenanfang = 0

    def weiter(k: int) -> int | None:
        while k < len(text) and text[k] in " \t>":
            k += 1
        ok = k < len(text) and (text[k] in _B64 | {"="} or text.startswith("\\/", k))
        return k if ok else None

    while i < len(text):
        umbruch = next((u for u in _UMBRUECHE if text.startswith(u, i)), None)
        maske = i >= 2 and text[i - 2] == "\\" and text[i - 1].isascii() and text[i - 1].isalnum()
        if umbruch and i and text[i - 1] in _B64 and not maske:
            j = i + len(umbruch)
            p = text[j] if j < len(text) and text[j] in "+-" else ""
            k = weiter(j + 1) if p else None
            if k is not None:
                i = k if text[zeilenanfang : zeilenanfang + 1] == p else j
                zeilenanfang = j
                continue
            k = weiter(j)
            if k is not None:
                i, zeilenanfang = k, j
                continue
        if text.startswith("\\/", i):
            aus.append("/")
            i += 2
            continue
        if text[i] in '\n"':
            zeilenanfang = i + 1
        elif text.startswith("\\n", i):
            zeilenanfang = i + 2
        aus.append(text[i])
        i += 1
    return re.sub("%[0-9A-Fa-f]{2}", lambda m: m.group().lower(), "".join(aus))


def _normalformen(text: str) -> set[str]:
    """Die Sichten der drei Lesarten, soweit sie sich vom Text unterscheiden (C2f). Ohne
    gemischten Entscheid ist die Lesart von C2e eine der beiden anderen."""
    lesarten = (_lesart(text, True), _lesart(text, False), _lesart_c2e(text))
    return {s for s in lesarten if s != text}


def _sichten(text: str) -> set[str]:
    """Die Sichten des Kerns, ohne Herkunft."""
    return {s for s, _ in geheimnisse._normalformen(text)}


def _eine_sicht(text: str) -> str:
    """Für Texte ohne `+`/`-` nach einer Falte: die eine Sicht, oder der Text selbst."""
    sichten = _sichten(text)
    assert len(sichten) <= 1, sichten
    return sichten.pop() if sichten else text


def _skel_sicht(text: str) -> str:
    """Die ungefaltete Sicht des Kerns (A1442)."""
    return geheimnisse._skelett(text).sicht


def _norm_teile(b: str) -> set[str]:
    """Was gegen die Normalform läuft (Befund 7): Base64-Formen und Randfenster ganz und als
    K-Stücke, von den Prozentformen mit kleinen Hexziffern nur, was ein `%` trägt."""
    teile: set[str] = set(_randfenster(b)) if len(b) >= 8 else set()
    for f in _base64_formen(b) if len(b) >= 8 else ():
        teile |= {*_stuecke(f), f}
    for f in {_klein(quote(b, safe="")), _klein(quote(b)), _klein(quote_plus(b))}:
        teile |= {s for s in (*_stuecke(f), f) if "%" in s}
    return teile


def _stuecke(form: str, n: int = K) -> Iterator[str]:
    return (form[i : i + n] for i in range(len(form) - n + 1))


def _gesperrt(text: str, bekannt: tuple[str, ...]) -> bool:
    try:
        ausgang_pruefen([text], bekannt=bekannt)
    except AusgangGesperrt:
        return True
    return False


_FALT = str.maketrans("ABCDEF", "abcdef")


def _skel(teil: str) -> str:
    """E31, unabhängig vom Kern: ohne `+`/`-`, `A`–`F` klein."""
    return teil.replace("+", "").replace("-", "").translate(_FALT)


def _skelett_ref(text: str) -> str:
    """Das gefaltete Skelett, unabhängig vom Kern: die Lesart „Präfix“ (Falten samt Präfix weg),
    dann jedes übrige `+`/`-` weg, dann gefaltet. Gleich für alle Lesarten der Normteile (E31),
    nicht für die Lesart „Daten“ mit Leerraum nach dem Präfix."""
    return _skel(_lesart(text, True))


def _skel_teile(b: str) -> set[str]:
    """Was gegen das Skelett läuft (A1161, V1): das Skelett jedes K-Stücks der Normteile mit
    mindestens 8 Zeichen, und das Skelett jeder Normform unter K Zeichen ohne Schwelle. Kürzere
    Fensterskelette sind erst mit der Lückenprüfung (W1) dabei."""
    if len(b) < 8:
        return set()
    stuecke = set(_randfenster(b))
    ganze: set[str] = set()
    for f in _base64_formen(b):
        stuecke |= set(_stuecke(f))
        ganze |= {f} if len(f) < K else set()
    for f in {_klein(quote(b, safe="")), _klein(quote(b)), _klein(quote_plus(b))}:
        stuecke |= {s for s in _stuecke(f) if "%" in s}
        ganze |= {f} if len(f) < K and "%" in f else set()
    return {s for t in stuecke if len(s := _skel(t)) >= 8} | {_skel(f) for f in ganze}


def _referenz(text: str, b: str) -> bool:
    """Zweite, naive Herleitung (T-k1): ein K-Stück einer Form oder eine ganze Form in einer der
    beiden Sichten, ein Randfenster in einer der Sichten, ein Skeletteil im Skelett der
    entmaskierten Sicht (E31, Plan Z.55) oder ein Normteil unter 8 Skelettzeichen in einer Lesart
    der entmaskierten Sicht (W1, A1161)."""
    entmaskiert = text.replace(MASKE, "-")
    sichten = {text, entmaskiert}
    rand = _randfenster(b) if len(b) >= 8 else frozenset()
    skelett = _skelett_ref(entmaskiert)
    kurz = {t.translate(_FALT) for t in _norm_teile(b) if 0 < len(_skel(t)) < 8}
    return (
        any(s in sicht for f in _formen(b) for s in (*_stuecke(f), f) for sicht in sichten)
        or any(s in sicht for s in rand for sicht in sichten)
        or any(s in skelett for s in _skel_teile(b))
        or _in_lesart(lambda lesart: any(s in lesart.translate(_FALT) for s in kurz), entmaskiert)
    )


def _fuell(b: str) -> str:
    zeichen = {z for f in _formen(b) for z in f}
    assert not zeichen & set(FREMD)
    return FREMD


# --- T-k1: Abgleich mit der Referenz ---------------------------------------------------------


@given(b=st.one_of(WERTE, WERTE_KURZ), data=st.data())
def test_k1_sperrt_genau_wenn_die_referenz_trifft(b: str, data: st.DataObject) -> None:
    form = data.draw(st.sampled_from(sorted(_formen(b))))
    i = data.draw(st.integers(0, len(form)))
    j = data.draw(st.integers(i, len(form)))
    vor = data.draw(st.text(alphabet=ZEICHEN + FREMD, max_size=K))
    nach = data.draw(st.text(alphabet=ZEICHEN + FREMD, max_size=K))
    text = vor + form[i:j] + nach
    if data.draw(st.booleans()):
        text = text.replace("-", MASKE)
    assert _gesperrt(text, (b,)) == _referenz(text, b)


def test_k1_kurzes_normteil_nur_ueber_die_lesart() -> None:
    """Review 6a-0, Befund 1, zwei feste Fälle. Der erste (`%25` hinter einem Umbruch) sperrt der
    Kern schon über `_normalformen`: er hält nur Kern und Referenz zusammen, ohne Falte keiner.
    Der zweite (gemischte Lesart) sperrt der Kern nur über W1 (`_kurz_funde`), die Referenz nur
    über ihren Zweig `_in_lesart`: er sichert beide, die Gegenproben ändern die Lesart."""
    b = " " * 6 + "%" + " " * 5
    assert _gesperrt("+++\n+++%25+++++", (b,))
    assert _referenz("+++\n+++%25+++++", b)
    assert not _gesperrt("+++%25+++++", (b,))
    assert not _referenz("+++%25+++++", b)
    b = "  % a b   "  # gemischte Lesart (Präfix und Daten): der Kern sperrt nur über W1
    t = "++%2\n+5\n+a+b+++"
    assert _gesperrt(t, (b,)) and _referenz(t, b)
    for ohne in ("++%25a+b+++", "++%2+5+a+b+++"):
        assert not _gesperrt(ohne, (b,)) and not _referenz(ohne, b)


# --- T-k2: jedes Stück ab K sperrt, ein kürzeres nicht ---------------------------------------


@given(b=WERTE, data=st.data())
def test_k2_jedes_stueck_ab_k_sperrt_ein_kuerzeres_nicht(b: str, data: st.DataObject) -> None:
    fuell = _fuell(b)
    form = data.draw(st.sampled_from(sorted(_formen(b))))
    laenge = data.draw(st.integers(K, len(form)))
    i = data.draw(st.integers(0, len(form) - laenge))
    vor = data.draw(st.text(alphabet=fuell, max_size=20))
    nach = data.draw(st.text(alphabet=fuell, max_size=20))
    assert _gesperrt(vor + form[i : i + laenge] + nach, (b,))
    i = data.draw(st.integers(0, len(form) - (K - 1)))
    kuerzer = vor + form[i : i + K - 1] + nach
    # E31 (A1161, Plan Z.56): Ein kürzeres Stück sperrt nur, wenn das Skelett ein Fenster trägt.
    assert _gesperrt(kuerzer, (b,)) == _referenz(kuerzer, b)


@given(b=WERTE_KURZ, data=st.data())
def test_k10_kurzer_wert_sperrt_mit_jedem_fenster_jeder_langen_form(
    b: str, data: st.DataObject
) -> None:
    """Codex 1: Ob Fenster gebildet werden, entscheidet die Länge der Form, nicht des Rohwerts."""
    lang = sorted(f for f in _formen(b) if len(f) >= K)
    assume(lang)
    form = data.draw(st.sampled_from(lang))
    i = data.draw(st.integers(0, len(form) - K))
    fuell = _fuell(b)
    vor = data.draw(st.text(alphabet=fuell, max_size=20))
    nach = data.draw(st.text(alphabet=fuell, max_size=20))
    assert _gesperrt(vor + form[i : i + K] + nach, (b,))


def test_k10_acht_umlaute() -> None:
    """Codex 1, Probe aus dem Befund: Prozent- und JSON-Form ab 12, Rohwert 8 Zeichen."""
    b = "ä" * 8
    assert _gesperrt(quote(b, safe="")[:K], (b,))
    assert _gesperrt(json.dumps(b)[1 : 1 + K], (b,))


@pytest.mark.parametrize("versatz", [0, 1, 2])
@pytest.mark.parametrize("kodierer", [base64.b64encode, base64.urlsafe_b64encode])
def test_base64_mitten_im_strom_sperrt(versatz: int, kodierer: Callable[[bytes], bytes]) -> None:
    """Leitstand (b): ein Wert in einem längeren Base64-Strom, jeder Versatz mod 3."""
    b = "harmloses Beispiel ä/+?"
    strom = kodierer(b"vorne " + b"x" * versatz + b.encode() + b" hinten").decode()
    assert not any(f in strom for f in _formen(b) - _base64_formen(b))  # nur Base64 trifft
    assert _gesperrt(f"daten: {strom}", (b,))
    assert not _gesperrt(f"daten: {kodierer(b'vorne hinten').decode()}", (b,))


def test_k2_prozentkodiertes_stueck_sperrt() -> None:
    """Codex 17 (Mk6): Das Stück kommt nur in der Prozentform vor, in keiner wörtlichen."""
    b = "harmlos wert/zwei ä"
    stueck = quote(b, safe="")[7:19]
    assert stueck == "%20wert%2Fzw"
    assert not any(stueck in f for f in (b, json.dumps(b)[1:-1], json.dumps(b, ensure_ascii=False)))
    assert _gesperrt(f"vor {stueck} nach", (b,))


# --- T-k3: Text ohne ein Zeichen irgendeiner Form sperrt nie -----------------------------------


@given(b=WERTE, data=st.data())
def test_k3_text_aus_fremden_zeichen_sperrt_nie(b: str, data: st.DataObject) -> None:
    zeichen = {z for f in _formen(b) for z in f}
    erlaubt = "".join(z for z in "ΩΨΦΣΠΛΔΓabcxyz0189 %-jkm" if z not in zeichen)
    assume(erlaubt)
    text = data.draw(st.text(alphabet=erlaubt, max_size=200))
    assert not _gesperrt(text, (b,))


# --- T-k4: nach `schwaerzen` sperrt der Ausgang nicht, außer in den drei richtigen Fällen ------

# Ohne Buchstaben aus GESCHWAERZT und ohne `u`, so trägt kein Wert ein Stück davon.
ZEICHEN_K4 = '0189 /+-_.~xyq"\\%'


@given(
    b=st.text(alphabet=ZEICHEN_K4, min_size=8, max_size=30),
    data=st.data(),
)
def test_k4_nach_schwaerzen_sperrt_der_ausgang_nicht(b: str, data: st.DataObject) -> None:
    fuell = _fuell(b)
    # Ein 12-Fenster von GESCHWAERZT ist das ganze Wort mit `[`: keine Form trägt eines davon.
    assert not {z for f in _formen(b) for z in f} & set("[]ä")
    formen = sorted(_formen(b))
    ausschnitt = st.sampled_from(formen).flatmap(
        lambda f: st.tuples(st.integers(0, len(f)), st.integers(0, len(f))).map(
            lambda ij: f[min(ij) : max(ij)]
        )
    )
    # Kalt-Review C2d 3: Falten als eigene Teile, so erreicht T-k4 die entfaltete Sicht.
    falten = st.sampled_from(["\n", "\r\n", "\\n", "\\r\\n", "\n  ", "\n+", "\n> ", "\\/"])
    teile = data.draw(
        st.lists(
            st.one_of(
                st.text(alphabet=fuell, max_size=8), st.sampled_from(formen), ausschnitt, falten
            )
        )
    )
    x = "".join(teile)
    assume(MASKE not in x)
    ausgang_pruefen([schwaerzen(x, bekannt=(b,))], bekannt=(b,))


def test_k4_maskierte_folge_wird_geschwaerzt() -> None:
    """B1 (A1164, dritte Fassung): Auch schon serialisiert wird geschwärzt (r2 K3 sah den Wert
    nicht), denn die Senke sucht auf dem Text und seiner entmaskierten Sicht. Die Maske zählt ganz
    zur Spanne, so bleibt kein Rest und das Netz gibt den Text frei."""
    x = "vor " + KURZ_BINDE.replace("-", MASKE) + " nach"
    assert schwaerzen(x, bekannt=(KURZ_BINDE,)) == f"vor {GESCHWAERZT} nach"
    assert not _gesperrt(schwaerzen(x, bekannt=(KURZ_BINDE,)), (KURZ_BINDE,))


def test_k4_bekanntes_wort_geschwaerzt_sperrt() -> None:
    """Codex 22: Trägt der Wert das Ersatzwort, trägt auch der geschwärzte Text ein Stück."""
    b = GESCHWAERZT + HARMLOS
    assert _gesperrt(schwaerzen(f"vor {b} nach", bekannt=(b,)), (b,))


def test_k4_bruchstueck_wird_geschwaerzt() -> None:
    """A885: Auch ein Bruchstück ab K schwärzt `schwaerzen`, der Ausgang sperrt danach nicht."""
    x = f"vor {HARMLOS[:13]} nach"
    assert _gesperrt(x, (HARMLOS,))
    assert schwaerzen(x, bekannt=(HARMLOS,)) == f"vor {GESCHWAERZT} nach"
    assert not _gesperrt(schwaerzen(x, bekannt=(HARMLOS,)), (HARMLOS,))


# --- T-k9: `schwaerzen` mit k-Grammen (A885) ---------------------------------------------------


@given(b=WERTE, data=st.data())
def test_k9_schwaerzen_laesst_kein_stueck_ab_k(b: str, data: st.DataObject) -> None:
    fuell = _fuell(b)
    form = data.draw(st.sampled_from(sorted(_formen(b))))
    laenge = data.draw(st.integers(K, len(form)))
    i = data.draw(st.integers(0, len(form) - laenge))
    vor = data.draw(st.text(alphabet=fuell, max_size=20))
    nach = data.draw(st.text(alphabet=fuell, max_size=20))
    aus = schwaerzen(vor + form[i : i + laenge] + nach, bekannt=(b,))
    assert not any(s in aus for f in _formen(b) for s in _stuecke(f))
    assert aus == vor + GESCHWAERZT + nach


def test_k9_angrenzende_stuecke_werden_eine_spanne() -> None:
    x = f"vor {HARMLOS[:K]}{HARMLOS2[:K]} nach"
    assert schwaerzen(x, bekannt=(HARMLOS, HARMLOS2)) == f"vor {GESCHWAERZT} nach"


def test_k9_kurze_werte_geben_keine_stuecke_in_schwaerzen() -> None:
    """Wie `ausgang_pruefen`: k-Gramme nur aus `nutzbar`, ganze Formen weiter aus allen Werten."""
    kurz = "ä" * 7  # Prozentform 42 Zeichen, der Wert selbst unter BEKANNT_MIN
    stueck = quote(kurz, safe="")[:K]
    assert schwaerzen(f"vor {stueck} nach", bekannt=(kurz,)) == f"vor {stueck} nach"
    assert schwaerzen(f"vor {kurz} nach", bekannt=(kurz,)) == f"vor {GESCHWAERZT} nach"


@pytest.mark.usefixtures("testrahmen")
def test_k9_rahmen_bleibt_beim_schwaerzen_stehen() -> None:
    """OFFEN 2 aus Teil 1: Die Rahmenausnahme gilt auch in `schwaerzen`."""
    assert schwaerzen(f"vor\n{KOPF}\nnach", bekannt=(SCHLUESSEL_TEXT,)) == f"vor\n{KOPF}\nnach"
    inhalt = "\n".join(INHALT)[:K]
    assert schwaerzen(f"vor {inhalt} nach", bekannt=(SCHLUESSEL_TEXT,)) == f"vor {GESCHWAERZT} nach"


# --- T-k8: `url_sichten` (A884) ----------------------------------------------------------------

# `%61` und `%77` sind ein kodiertes `a` und `w`: Seit C2d treffen die Fenster der Prozentform mit
# kleinen Hexziffern schon roh. So bleibt die rohe Adresse frei, nur die dekodierte Sicht trifft.
_URL_FAELLE = {
    "pfad": "https://forgejo.example.org/api/harm:%20w%2047/x",
    "nutzer": "https://h%61rm%3a%20%77%2047@forgejo.example.org/",
    # Der kodierte Host wird eingesetzt: Die Hostregel des Architekturtests liest die wörtliche
    # Zeile und hielte `harm` für einen Hostnamen.
    "host": "https://{}.example.org/".format("h%61rm%3a%20%77%2047"),
    "schluessel": "https://forgejo.example.org/?harm:+w+47=1",
    "wert": "https://forgejo.example.org/?a=1&q=harm:+w+47",
    "fragment": "https://forgejo.example.org/#harm:%20w%2047",
    "fragment_als_query": "https://forgejo.example.org/#q=harm:+w+47",
    "schluessel_ohne_wert": "https://forgejo.example.org/?h%61rm%3a%20%77%2047",
}


@pytest.mark.parametrize("stelle", sorted(_URL_FAELLE))
def test_k8_url_sichten_finden_den_dekodierten_wert(stelle: str) -> None:
    url = _URL_FAELLE[stelle]
    assert not _gesperrt(url, (KURZ_PFAD,))  # die rohe Form allein findet nichts (M8)
    with pytest.raises(AusgangGesperrt):
        ausgang_pruefen(geheimnisse.url_sichten(url), bekannt=(KURZ_PFAD,))


def test_k8_url_sichten_ohne_wert_sperrt_nicht() -> None:
    url = "https://forgejo.example.org/api/v1/repos/a/b/issues?state=open&page=2#x"
    sichten = geheimnisse.url_sichten(url)
    assert sichten[0] == url
    ausgang_pruefen(sichten, bekannt=(KURZ_PFAD, HARMLOS))


def test_k8_url_sichten_kennwortstelle() -> None:
    """Die Kennwort-Sicht (Phase T, Leitstand 14.12.): `HARMLOS` steht prozentkodiert an der
    Stelle des Kennworts. Roh findet ihn kein Fenster, erst die dekodierte Adresse trifft. Die
    Zeile trägt die einzige Marke dieses Falls (Freigabe des Eigentümers 15.12., Literal B′)."""
    url = "https://benutzer:h%61rml%6fsw%65rt%34711@host.example.org/"  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 15.12.2026  # noqa: E501
    assert not _gesperrt(url, (HARMLOS,))
    with pytest.raises(AusgangGesperrt):
        ausgang_pruefen(geheimnisse.url_sichten(url), bekannt=(HARMLOS,))


def test_k8_schluesselblock_in_der_dekodierten_sicht(monkeypatch: pytest.MonkeyPatch) -> None:
    """`_PEM_BLOCK` läuft auch auf den dekodierten Sichten (Leitstand b). Der harmlose Kopf des
    Prüfkörpers steht für das Muster."""
    monkeypatch.setattr(geheimnisse, "_PEM_BLOCK", re.compile(re.escape(KOPF)))
    url = "https://forgejo.example.org/?a=" + quote(KOPF, safe="")
    assert not _gesperrt(url, ())
    with pytest.raises(AusgangGesperrt):
        ausgang_pruefen(geheimnisse.url_sichten(url), bekannt=())


# --- T-k5: entmaskierte Sicht (Codex 21, Mk1) ------------------------------------------------


def test_k5_maschinenblock_mit_maskiertem_wert_sperrt() -> None:
    assert len(KURZ_BINDE) < K  # nur als Ganzes gesucht, es gibt keine Stücke
    text = kommentar.maschinenblock({"ausgabe": {"t": KURZ_BINDE}}) + "\n\nNachsatz"
    assert not any(f in text for f in _formen(KURZ_BINDE))  # die wörtliche Sicht findet nichts
    assert _gesperrt(text, (KURZ_BINDE,))


def test_k5_kurzer_wert_woertlich_sperrt() -> None:
    """Mk8: Werte mit 8 bis 11 Zeichen bleiben als Ganzes in der Prüfung."""
    assert _gesperrt(f"vor {KURZ_BINDE} nach", (KURZ_BINDE,))
    assert _gesperrt(KURZ_BINDE, (KURZ_BINDE,))  # der ganze Text
    assert _gesperrt("vor " + KURZ_BINDE, (KURZ_BINDE,))  # am Textende
    assert not _gesperrt(f"vor {KURZ_BINDE[:-1]} nach", (KURZ_BINDE,))


# --- T-k6: feste Rahmenzeilen (A851, Codex 8) ------------------------------------------------

KOPF, *INHALT, ENDE = SCHLUESSEL_TEXT.split("\n")


@pytest.fixture
def testrahmen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Die Rahmenzeilen des vorhandenen Prüfkörpers statt der festen Zeilen des Produkts."""
    monkeypatch.setattr(geheimnisse, "RAHMENZEILEN", frozenset({KOPF, ENDE}))


@pytest.mark.usefixtures("testrahmen")
@pytest.mark.parametrize(
    "text",
    [KOPF, ENDE, f"vor\n{KOPF}\nnach", KOPF + "\\n", "\\n" + ENDE],
)
def test_k6_rahmen_allein_sperrt_nicht(text: str) -> None:
    assert not _gesperrt(text, (SCHLUESSEL_TEXT,))


@pytest.mark.usefixtures("testrahmen")
def test_k6_inhalt_sperrt() -> None:
    inhalt = "\n".join(INHALT)[:K]
    assert _gesperrt(f"vor {inhalt} nach", (SCHLUESSEL_TEXT,))
    assert _gesperrt(SCHLUESSEL_TEXT, (SCHLUESSEL_TEXT,))


@pytest.mark.usefixtures("testrahmen")
@pytest.mark.parametrize("vorn", [1, 3, K - 2])
@pytest.mark.parametrize("seite", ["kopf", "ende"])
def test_k6_fenster_ueber_die_rahmengrenze_sperrt(vorn: int, seite: str) -> None:
    """Codex 8: Ein Fenster mit auch nur einem Inhaltszeichen sperrt, wörtlich und in JSON, an
    der Grenze zum Kopf (`vorn` Inhaltszeichen am Ende) und zur END-Zeile (`vorn` am Anfang)."""
    if seite == "kopf":
        grenze = len(KOPF) + 1  # erstes Inhaltszeichen
        fenster = SCHLUESSEL_TEXT[grenze - (K - vorn) : grenze + vorn]
    else:
        grenze = len(SCHLUESSEL_TEXT) - len(ENDE) - 1  # Umbruch vor der END-Zeile
        fenster = SCHLUESSEL_TEXT[grenze - vorn : grenze - vorn + K]
    assert len(fenster) == K
    assert _gesperrt(fenster, (SCHLUESSEL_TEXT,))
    als_json = json.dumps(fenster)[1:-1]  # der Umbruch wird zu zwei Zeichen
    als_json = als_json[-K:] if seite == "kopf" else als_json[:K]
    assert _gesperrt(als_json, (SCHLUESSEL_TEXT,))


@pytest.mark.usefixtures("testrahmen")
def test_k6_rahmen_mit_crlf() -> None:
    """A851: `\r\n` am Rahmen zählt zum Rahmen, das letzte Inhaltszeichen davor nicht."""
    wert = SCHLUESSEL_TEXT.replace("\n", "\r\n")
    assert not _gesperrt("\r\n" + ENDE, (wert,))
    assert not _gesperrt(KOPF + "\r\n", (wert,))
    assert _gesperrt(INHALT[-1][-1] + "\r\n" + ENDE[: K - 3], (wert,))


@pytest.mark.usefixtures("testrahmen")
@pytest.mark.parametrize("umbruch", ["\n", "\r\n"])
def test_k6_fenster_ueber_zwei_rahmenzeilen_sperrt(umbruch: str) -> None:
    """Codex 2: Ausgenommen ist nur ein Fenster in EINER Rahmenzeile samt ihrem Umbruch."""
    wert = f"{KOPF}{umbruch}{ENDE}"
    fenster = KOPF[-5:] + umbruch + ENDE[: K - 5 - len(umbruch)]
    assert len(fenster) == K
    assert _gesperrt(fenster, (wert,))
    assert _gesperrt(json.dumps(fenster)[1 : 1 + K], (wert,))
    assert not _gesperrt(KOPF + umbruch, (wert,))  # eine Zeile samt Umbruch bleibt frei
    assert not _gesperrt(umbruch + ENDE, (wert,))


@pytest.mark.usefixtures("testrahmen")
@pytest.mark.parametrize("versatz", [0, 1, 2])
def test_k6_base64_fenster_nur_aus_dem_rahmen_ist_frei(versatz: int) -> None:
    """Codex 2 für Base64, in jeder Lage mod 3: Ein Fenster, dessen Bits ganz aus der Kopfzeile
    stammen, ist frei, eines über die Grenze zum Inhalt sperrt."""
    roh = base64.b64encode(b"x" * versatz + SCHLUESSEL_TEXT.encode()).decode()
    erstes = (8 * versatz + 5) // 6  # das erste Zeichen ohne Bits von davor
    assert not _gesperrt(roh[erstes : erstes + K], (SCHLUESSEL_TEXT,))
    inhalt = 8 * (versatz + len(KOPF) + 1) // 6  # das erste Zeichen mit Bits aus dem Inhalt
    assert _gesperrt(roh[inhalt + 1 - K : inhalt + 1], (SCHLUESSEL_TEXT,))
    assert not _gesperrt(roh[inhalt - K : inhalt], (SCHLUESSEL_TEXT,))
    letztes = len(SCHLUESSEL_TEXT) - len(ENDE) - 2  # letztes Inhaltsbyte vor `\n` und ENDE
    j = (8 * (versatz + letztes) + 7) // 6  # das letzte Zeichen mit Bits aus dem Inhalt
    assert _gesperrt(roh[j : j + K], (SCHLUESSEL_TEXT,))
    assert not _gesperrt(roh[j + 1 : j + 1 + K], (SCHLUESSEL_TEXT,))


@pytest.mark.usefixtures("testrahmen")
def test_k6_einzelnes_cr_am_ende_ist_inhalt() -> None:
    """Codex 2: `\r` ohne `\n` gehört nicht zum Rahmen."""
    wert = SCHLUESSEL_TEXT + "\r"
    assert _gesperrt(ENDE[-(K - 1) :] + "\r", (wert,))
    assert not _gesperrt(ENDE, (wert,))


@pytest.mark.usefixtures("testrahmen")
def test_k6_wert_nur_aus_rahmen_sperrt_als_ganzes() -> None:
    """A851: Ohne Inhalt hat der Wert keine Stücke, er bleibt als Ganzes in der Prüfung."""
    wert = f"{KOPF}\n{ENDE}"
    assert _gesperrt(f"vor {wert} nach", (wert,))
    assert not _gesperrt(f"vor {KOPF} nach", (wert,))


@pytest.mark.usefixtures("testrahmen")
def test_k6_bekannter_wert_im_rahmen_sperrt() -> None:
    """A851 eng: Der Rahmen nimmt nur sich selbst aus, nie den Text zwischen zwei Rahmenzeilen."""
    assert _gesperrt(f"{KOPF}\n{HARMLOS}\n{ENDE}", (HARMLOS,))
    assert _gesperrt(f"{KOPF}\n{HARMLOS}\n{ENDE}", (HARMLOS, SCHLUESSEL_TEXT))


def test_rahmenzeilen_des_produkts_sind_feste_zeilen_ohne_schluessel() -> None:
    """A851: wörtliche Zeilen, kein Muster, kein Schlüsselkopf (den sperrt `_PEM_BLOCK`).
    Codex 8: genau die zwei öffentlichen Zertifikatszeilen, keine mehr, keine weniger."""
    assert geheimnisse.RAHMENZEILEN == {"-----BEGIN CERTIFICATE-----", "-----END CERTIFICATE-----"}
    for zeile in geheimnisse.RAHMENZEILEN:
        assert re.fullmatch(r"-{5}(?:BEGIN|END) [A-Z ]+-{5}", zeile), zeile
        assert "PRIVATE" not in zeile


@given(st.text())
def test_formen_kodieren_zeichen_fuer_zeichen(w: str) -> None:
    """Die Rahmenmaske (A851) setzt voraus: Jede Form ist die Folge der Formen ihrer Zeichen."""
    for kodierung in geheimnisse._KODIERUNGEN:
        assert "".join(kodierung(z) for z in w) == kodierung(w)
    if w:
        zeichenweise = {k(w) for k in geheimnisse._KODIERUNGEN}
        alsbase64 = _base64_formen(w) if len(w) >= 8 else set()  # Base64 ab BEKANNT_MIN
        assert zeichenweise | alsbase64 == geheimnisse._formen(w)
        if len(w) >= 8:
            assert _formen(w) == geheimnisse._formen(w)


def test_kurzer_wert_hat_keine_base64_form() -> None:
    """Kalt-Review 2: `schwaerzen` filtert nicht, ein Wert wie „t“ schwärzte sonst jedes „d“."""
    assert schwaerzen("d0d0 Abc", bekannt=("t",)) == "d0d0 Abc"


def test_url_sichten_sperrt_eine_unzerlegbare_adresse_ohne_wert() -> None:
    """Kalt-Review 3: Die Meldung von `urlsplit` trägt Teile der Adresse."""
    with pytest.raises(AusgangGesperrt) as fehler:
        geheimnisse.url_sichten("https://[" + HARMLOS + "/x")
    e = fehler.value
    assert e.__cause__ is None and e.__suppress_context__
    assert HARMLOS not in "".join(traceback.format_exception(e))


@pytest.mark.parametrize("aufruf", ["ausgang", "schwaerzen"])
def test_kodierfehler_endet_ohne_wert(aufruf: str) -> None:
    """Codex 6: Ein nicht kodierbarer Wert (isoliertes Surrogat) endet mit einer festen
    Ausnahme. Weder sie noch ihre Kette trägt den Wert."""
    wert = HARMLOS + "\ud800"
    with pytest.raises(geheimnisse.WertNichtKodierbar) as fehler:
        if aufruf == "ausgang":
            ausgang_pruefen(["x"], bekannt=(wert,))
        else:
            schwaerzen("x", bekannt=(wert,))
    e = fehler.value
    assert e.__cause__ is None
    assert e.__context__ is None
    assert HARMLOS not in repr(e) + str(e) + repr(e.args)
    assert str(pickle.loads(pickle.dumps(e))) == str(e)


def test_kodierfehler_in_einer_fehlerbehandlung_zeigt_die_aeussere_ausnahme_nicht() -> None:
    """Review 5: Läuft die Schwärzung selbst im `except` (forgejo.py beim Transportfehler), ist
    die äußere Ausnahme der Text, der geschwärzt werden sollte. Die Ausgabe zeigt ihn nicht."""
    try:
        try:
            raise ConnectionError(f"Verbindung mit {HARMLOS} gescheitert")
        except ConnectionError as aussen:
            schwaerzen(str(aussen), bekannt=(HARMLOS, HARMLOS2 + "\ud800"))
    except geheimnisse.WertNichtKodierbar as e:
        ausgabe = "".join(traceback.format_exception(e))
        assert e.__cause__ is None
        assert e.__suppress_context__
    assert "WertNichtKodierbar" in ausgabe
    assert HARMLOS not in ausgabe
    assert HARMLOS2 not in ausgabe


# --- T-k7 und die übrigen Bausteine ----------------------------------------------------------


def test_k7_harmlos_und_harmlos2_teilen_kein_stueck() -> None:
    assert not set(_stuecke(HARMLOS)) & set(_stuecke(HARMLOS2))
    assert not _gesperrt(HARMLOS, (HARMLOS2,))


def test_nutzbar_filtert_kurze_werte_und_dubletten() -> None:
    assert nutzbar(["", "1234567", "12345678", HARMLOS, "12345678"]) == ("12345678", HARMLOS)
    assert nutzbar([HARMLOS2, HARMLOS]) == (HARMLOS2, HARMLOS)  # Reihenfolge bleibt


def test_wert_schwaerzen_laesst_kurze_werte_stehen() -> None:
    """Wie das Paket (A832): ein kurzer Platzhalter verstümmelt keine Struktur."""
    assert wert_schwaerzen({"ab": 1, "ac": 2}, ("b", "c")) == {"ab": 1, "ac": 2}


def test_sperre_uebersteht_pickle() -> None:
    fehler = pickle.loads(pickle.dumps(AusgangGesperrt()))
    assert isinstance(fehler, AusgangGesperrt)
    assert str(fehler) == "Ausgang gesperrt: enthält einen geschützten Wert"


@pytest.mark.parametrize(
    "aufruf",
    [
        lambda: nutzbar(HARMLOS),
        lambda: ausgang_pruefen(["x"], bekannt=HARMLOS),
        lambda: ausgang_pruefen(HARMLOS, bekannt=(HARMLOS2,)),
        lambda: wert_schwaerzen({"a": "b"}, HARMLOS),
    ],
)
def test_nackter_str_ist_ein_typfehler(aufruf: Callable[[], object]) -> None:
    with pytest.raises(TypeError):
        aufruf()


def test_meldung_traegt_keinen_wert() -> None:
    with pytest.raises(AusgangGesperrt) as fehler:
        ausgang_pruefen(["a", f"b {HARMLOS} c"], bekannt=(HARMLOS,))
    assert str(fehler.value) == "Ausgang gesperrt: enthält einen geschützten Wert"
    assert "harmlos" not in repr(fehler.value)


def test_schluesselblock_sperrt_ohne_bekannte_werte(monkeypatch: pytest.MonkeyPatch) -> None:
    """Der Ausgang prüft `_PEM_BLOCK` auch ohne `bekannt`. Hier steht der harmlose Kopf des
    Prüfkörpers für das Muster, so braucht der Test keinen Schlüsselkopf."""
    monkeypatch.setattr(geheimnisse, "_PEM_BLOCK", re.compile(re.escape(KOPF)))
    assert _gesperrt(f"vor {KOPF} nach", ())
    assert _gesperrt(kommentar.maschinenblock({"t": KOPF}), ())  # maskiert im Block
    assert not _gesperrt(f"vor {KOPF[1:]} nach", ())


def test_wert_schwaerzen_erfasst_schluessel_und_werte() -> None:
    """Mk3: auch str-Schlüssel; tuple kommt als list zurück; andere Typen bleiben."""
    roh = {HARMLOS: [HARMLOS, 1, None, True, (f"a {HARMLOS}",)], "n": 2.5}
    assert wert_schwaerzen(roh, (HARMLOS,)) == {
        GESCHWAERZT: [GESCHWAERZT, 1, None, True, [f"a {GESCHWAERZT}"]],
        "n": 2.5,
    }


@given(st.text(alphabet="ab\n\r\x0c\x85-" + HARMLOS))
def test_zeilentreu_behaelt_jeden_umbruch(x: str) -> None:
    """Mk2: Jeder Ersatz trägt die `\\n` seiner Spanne weiter."""
    aus = schwaerzen(x + f"\n{HARMLOS}\n", bekannt=(HARMLOS,), zeilentreu=True)
    assert aus.count("\n") == (x + f"\n{HARMLOS}\n").count("\n")


def test_zeilentreu_traegt_die_umbrueche_eines_mehrzeiligen_werts() -> None:
    wert = "harmlos\nwert\n4711"
    assert schwaerzen(f"a {wert} b", bekannt=(wert,), zeilentreu=True) == f"a {GESCHWAERZT}\n\n b"
    assert schwaerzen(f"a {wert} b", bekannt=(wert,)) == f"a {GESCHWAERZT} b"


# --- C2d: Codex-Befunde 1–4 zu f988379 ---------------------------------------------------------

_DAVOR = (b"", b"x", b"xy", b"\xff", b"\xff\xff", b"\x0f", b"ab\x03", b"\x00\x0c")
_DAHINTER = (b"", b"z", b"\xff", b"\xf0", b"\xc0\x00", b"zz", b"\x30")


@pytest.mark.parametrize("b", ["BeispieltextX", "harmloses Beispiel ä/+?", "Beispiel"])
@pytest.mark.parametrize("kodierer", [base64.b64encode, base64.urlsafe_b64encode])
def test_c2d_base64_jedes_fenster_mit_wertbits_sperrt(
    b: str, kodierer: Callable[[bytes], bytes]
) -> None:
    """Codex C2d 1: Auch die Randzeichen, deren 6 Bit nur zum Teil aus dem Wert stammen, gehören
    zum Stück. Jedes K-Fenster, dessen Zeichen alle mindestens ein Bit des Werts tragen, sperrt."""
    v = b.encode()
    for davor in _DAVOR:
        for dahinter in _DAHINTER:
            strom = kodierer(davor + v + dahinter).decode()
            von, bis = 8 * len(davor) // 6, -(-8 * (len(davor) + len(v)) // 6)
            for i in range(von, bis - K + 1):
                assert _gesperrt(strom[i : i + K], (b,)), (davor, dahinter, i)


def test_c2d_eigenstaendiges_base64_mit_padding_sperrt_und_wird_geschwaerzt() -> None:
    """Codex C2d 1, Gegenprobe: das Ende der regulären Darstellung samt Schlusszeichen und `=`."""
    b = "BeispieltextX"
    ende = base64.b64encode(b.encode()).decode()[-K:]
    assert ende.endswith("==")
    assert _gesperrt(ende, (b,))
    assert ende not in schwaerzen(f"daten: {ende}", bekannt=(b,))


@pytest.mark.parametrize("breite", [64, 76])
@pytest.mark.parametrize("umbruch", ["\r\n", "\n"])
def test_c2d_gefaltetes_base64_sperrt_und_wird_geschwaerzt(breite: int, umbruch: str) -> None:
    """Codex C2d 2: Der Wert beginnt sechs Rohbytes vor der Faltgrenze, kein K-Fenster liegt ganz
    in einer Zeile. Die Prüfung sieht über die Faltung hinweg, die Schwärzung auch."""
    b = "BeispieltextX"

    def gefaltet(mitte: bytes) -> str:
        strom = base64.b64encode(b"a" * (breite * 3 // 4 - 6) + mitte + b"b" * 40).decode()
        return umbruch.join(strom[i : i + breite] for i in range(0, len(strom), breite))

    text = gefaltet(b.encode())
    assert not any(
        s in zeile for zeile in text.split(umbruch) for f in _formen(b) for s in _stuecke(f)
    )
    assert _gesperrt(text, (b,))
    # Genau die Zeichen mit einem Bit des Werts (Strom [von, bis)) und die Falte dazwischen
    # werden ein `[geschwärzt]`: eine Spanne ohne Rückabbildung läge um die Falte verschoben.
    vor = breite * 3 // 4 - 6
    von, bis = 8 * vor // 6, -(-8 * (vor + len(b)) // 6)

    def stelle(i: int) -> int:
        return i + (i // breite) * len(umbruch)

    erwartet = text[: stelle(von)] + GESCHWAERZT + text[stelle(bis - 1) + 1 :]
    assert schwaerzen(text, bekannt=(b,)) == erwartet
    assert not _gesperrt(erwartet, (b,))
    assert not _gesperrt(gefaltet(b"c" * len(b)), (b,))  # Gegenprobe: ohne den Wert frei


@pytest.mark.parametrize("falte", ["\\n", "\\r\\n", "\n  ", "\r\n\t"])
def test_c2d_maskierte_und_eingerueckte_falte_sperrt(falte: str) -> None:
    """Plan-Review C2d 4: Im JSON-Maschinenblock steht die Falte als `\\n`, in YAML und MIME
    folgt ihr Einrückung."""
    b = "BeispieltextX"
    strom = base64.b64encode(b"a" * 42 + b.encode() + b"b" * 40).decode()
    text = falte.join(strom[i : i + 64] for i in range(0, len(strom), 64))
    assert _gesperrt(text, (b,))
    assert not _gesperrt(schwaerzen(text, bekannt=(b,)), (b,))


@pytest.mark.parametrize("falte", ["\n", "\r\n", "\\n", "\\r\\n"])
def test_c2e_falte_nach_einem_base64_zeichen(falte: str) -> None:
    """Codex C2d-Nachtrag 1 (Leitstand: eine Normalform): Ein Base64-Zeichen vor dem Umbruch
    genügt, die frühere Schwelle von 16 Zeichen ließ den Stromanfang frei."""
    assert _skel_sicht("A" + falte + "B") == "AB"
    assert _skel_sicht("A." + falte + "B") == "A." + falte + "B"
    assert _skel_sicht("A" + falte + ".B") == "A" + falte + ".B"
    assert _skel_sicht("A" + falte + "  =") == "A="
    assert _skel_sicht("A\\n" + falte + "B") == "A\\n" + falte + "B"  # Maske
    assert _eine_sicht("A" + falte + "B") == "AB"
    assert _eine_sicht("A." + falte + "B") == "A." + falte + "B"
    assert _eine_sicht("A" + falte + ".B") == "A" + falte + ".B"
    assert _eine_sicht("A" + falte + "  =") == "A="
    assert _eine_sicht("A\\n" + falte + "B") == "A\\n" + falte + "B"  # Maske


def test_c2f_zwei_lesarten() -> None:
    """E31 bildet eine Sicht ohne Entscheid und ohne Blick auf eine andere Zeile."""
    assert _skel_sicht("+abc\n+def") == "abcdef"
    assert _skel_sicht("-abc\n-def\n-ghi") == "abcdefghi"
    assert _skel_sicht("abc\n+def") == "abcdef"
    assert _skel_sicht("+abc\n-def") == "abcdef"
    assert _skel_sicht("> abc\n> def") == "> abcdef"
    assert _skel_sicht("> > abc\\n> > def") == "> > abcdef"
    assert _skel_sicht("x.\n+abc\n+def") == "x.\nabcdef"
    json_diff = '{"patch": "-abc\\n-def"}'
    assert _skel_sicht(json_diff) == '{"patch": "abcdef"}'
    assert _skel_sicht('+satz = "abc\n+def') == 'satz = "abcdef'  # Codex C2e 3
    assert f"{GESCHWAERZT} abcdef" in _skel_sicht(f"{GESCHWAERZT} abc\n-def")  # Codex C2e 2
    # Bis `_normalformen` im Kern fällt (6a-1/6a-2): die festen Sichtmengen von 3f2321c (F2, MU2)
    assert _sichten("+abc\n+def") == {"+abcdef", "+abc+def"}
    assert _sichten("-abc\n-def\n-ghi") == {"-abcdefghi", "-abc-def-ghi"}
    assert _sichten("abc\n+def") == {"abcdef", "abc+def"}
    assert _sichten("+abc\n-def") == {"+abcdef", "+abc-def"}
    assert _sichten("> abc\n> def") == {"> abcdef"}
    assert _sichten("> > abc\\n> > def") == {"> > abcdef"}
    assert _sichten("x.\n+abc\n+def") == {"x.\n+abcdef", "x.\n+abc+def"}
    assert _sichten(json_diff) == {'{"patch": "-abcdef"}', '{"patch": "-abc-def"}'}
    assert '+satz = "abcdef' in _sichten('+satz = "abc\n+def')  # Codex C2e 3
    assert f"{GESCHWAERZT} abcdef" in _sichten(f"{GESCHWAERZT} abc\n-def")  # Codex C2e 2


def test_c2e_schraegstrich_und_hexziffern() -> None:
    """Codex C2d-Nachtrag 5 und 6: `\\/` wird `/`, `%XX` klein, beides auch ohne Falte."""
    assert _eine_sicht("a\\/b%C3%a4%2F") == "a/b%c3%a4%2f"
    assert _eine_sicht("abc\\n\\/def") == "abc/def"
    assert _skel_sicht("a\\/b%C3%a4%2F") == "a/b%C3%a4%2F"  # E31: `\` fällt, `%XX` bleibt
    assert _skel_sicht("abc\\n\\/def") == "abc/def"  # die Falte vor `\/` fällt mit


@given(st.text(alphabet='Ab+-/= >\t\n\r\\nr%C3fx."', max_size=40))
def test_c2e_normalform_wie_die_referenz_mit_herkunft(text: str) -> None:
    """Kern und Referenz bilden dasselbe gefaltete Skelett. Jedes ungefaltete Zeichen stammt
    von der genannten Stelle im Text, die Herkunft steigt streng."""
    sk = geheimnisse._skelett(text)
    assert sk.sicht.translate(geheimnisse._FALT) == _skelett_ref(text)
    assert len(sk.herkunft) == len(sk.sicht)
    assert all(text[h] == z for h, z in zip(sk.herkunft, sk.sicht, strict=True))
    assert all(a < b for a, b in itertools.pairwise(sk.herkunft))


@given(st.text(alphabet='Ab+-/= >\t\n\r\\nr%C3fx."', max_size=40))
def test_c2e_alte_lesarten_wie_die_referenz(text: str) -> None:
    """Bis der Kernteil fällt (6a-1, 6a-2): `_normalformen` läuft im Netz (`ausgang_pruefen`,
    `herkunft_bilden=False`) und in der Senke weiter. Kern (Regex) und Referenz (Zeichen für
    Zeichen) bilden dieselben Sichten, ohne Dubletten, mit steigender Herkunft."""
    assert "YWI+Y2Q+ZWZn" in _sichten("YWI\n+Y\n+2Q+ZWZn")  # gemischte Falte, Entscheid C2e
    sichten = geheimnisse._normalformen(text)
    assert {s for s, _ in sichten} == _normalformen(text)
    assert len(sichten) == len({s for s, _ in sichten})
    ohne = geheimnisse._normalformen(text, herkunft_bilden=False)
    assert [s for s, _ in ohne] == [s for s, _ in sichten] and not any(h for _, h in ohne)
    for sicht, herkunft in sichten:
        assert sicht != text
        assert len(herkunft) == len(sicht)
        assert all(text[h] in (z, z.upper()) for h, z in zip(herkunft, sicht, strict=True))
        assert all(a < b for a, b in itertools.pairwise(herkunft))


def test_c2d_wert_ueber_pfad_und_query() -> None:
    """Plan-Review C2d 6: Die ganze Adresse dekodiert findet einen Wert über Komponentengrenzen."""
    with pytest.raises(AusgangGesperrt):
        ausgang_pruefen(geheimnisse.url_sichten("/abc%64ef?g%68ijkl"), bekannt=("abcdef?ghijkl",))


@given(w=st.text(alphabet=ZEICHEN, min_size=8, max_size=40))
def test_c2d_formen_und_herkunft_laufen_gleich(w: str) -> None:
    """Plan-Review C2d 8: Die Rahmenmaske liest `_formen_mit_herkunft`, alles andere `_formen`."""
    mit_herkunft = geheimnisse._formen_mit_herkunft(w)
    assert {t for t, _, _ in mit_herkunft} - {""} == geheimnisse._formen(w)
    for text, anf, end in mit_herkunft:
        assert len(anf) == len(end) == len(text)
        # Codex C2d-Nachtrag 9: Ein Zeichen jeder Form stammt aus höchstens zwei Zeichen des
        # Werts (ein Base64-Zeichen aus höchstens zwei Bytes), die erste Stelle aus den ersten
        # beiden. Die Mutante „der ganze Wert als Herkunft“ fällt hier.
        assert all(0 <= a < e <= len(w) and e - a <= 2 for a, e in zip(anf, end, strict=True))
        assert not anf or anf[0] <= 1
    for fenster, von, bis in geheimnisse._randstuecke(w):
        assert len(fenster) == K and 0 <= von < bis <= len(w)


def test_c2d_query_als_ganzes_dekodiert() -> None:
    """Codex C2d 3: Die dekodierte Query fehlte als Ganzes."""
    sichten = geheimnisse.url_sichten("/?abc%64ef=g%68ijkl")
    assert "abcdef=ghijkl" in sichten
    with pytest.raises(AusgangGesperrt):
        ausgang_pruefen(sichten, bekannt=("abcdef=ghijkl",))
    assert "ab cd=e f" in geheimnisse.url_sichten("/?ab+c%64=e+f")
    assert "ab cd=e f" in geheimnisse.url_sichten("/#ab+c%64=e+f")


def test_c2d_kleine_hexziffern_sperren_und_werden_geschwaerzt() -> None:
    """Codex C2d 4: `quote` schreibt große Hexziffern, andere Kodierer kleine."""
    w = "ä" * 8
    stueck = quote(w).lower()[:K]
    assert stueck != quote(w)[:K]
    text = f"vor {stueck} nach"
    assert _gesperrt(text, (w,))
    assert schwaerzen(text, bekannt=(w,)) != text


# --- C2e: Codex-Nachtrag zu C2d (7205abf), eine Normalform -------------------------------------


@pytest.mark.parametrize("zeichen", ["\t", "\r", "\n"])
def test_c2e_url_mit_eingebettetem_steuerzeichen(zeichen: str) -> None:
    """Codex C2d-Nachtrag 3 (Rückschritt): `urlsplit` entfernt Tab, CR und LF, die dekodierte
    Adresse behält sie. Die Sicht auf die so bereinigte Adresse findet den Wert wieder."""
    b = "BeispieltextX"
    adresse = f"/Beispiel%74e{zeichen}xtX?q=1"
    assert not any(_gesperrt(s, (b,)) for s in (adresse, unquote(adresse)))
    with pytest.raises(AusgangGesperrt):
        ausgang_pruefen(geheimnisse.url_sichten(adresse), bekannt=(b,))


_FALTEN = ["\n", "\r\n", "\\n", "\\r\\n", "\n  ", "\n+", "\n-", "\n> ", "\r\n> > "]


@pytest.mark.parametrize("falte", _FALTEN)
@pytest.mark.parametrize("vorlauf", [0, 24])
@pytest.mark.parametrize("b", ["BeispieltextX", "Beispiel? Grüße?"])
def test_c2e_falte_an_jeder_stelle_des_werts(falte: str, vorlauf: int, b: str) -> None:
    """Codex C2d-Nachtrag 1, 4, 5: Die Falte steht an jeder inneren Stelle der Base64-Zeichen des
    Werts, in allen drei Lagen, am Stromanfang und nach 24 Bytes Vorlauf. Trägt jede Zeile ein
    Präfix (Diff `+`/`-`, Zitat `>`), trägt es auch die erste. Im JSON steht `/` als `\\/`."""
    v = b.encode()
    praefix = falte.lstrip("\r\n").replace("\\r", "").replace("\\n", "").lstrip(" ")
    json_falte = falte.startswith("\\")
    for versatz in range(3):
        davor = b"x" * (vorlauf + versatz)
        strom = base64.b64encode(davor + v + b"y" * 6).decode()
        von, bis = 8 * len(davor) // 6, -(-8 * len(davor + v) // 6)
        for p in range(von + 1, bis):
            vorn, hinten = strom[:p], strom[p:]
            if json_falte:
                vorn, hinten = vorn.replace("/", "\\/"), hinten.replace("/", "\\/")
            text = praefix + vorn + falte + hinten
            assert _gesperrt(text, (b,)), (versatz, p)
            assert not _gesperrt(schwaerzen(text, bekannt=(b,)), (b,)), (versatz, p)
            if praefix in ("+", "-"):  # Kalt-Review C2e: der Diff als JSON-Wert
                assert _gesperrt(json.dumps({"patch": text}), (b,)), (versatz, p)
    leer = base64.b64encode(b"x" * vorlauf + b"c" * len(v) + b"y" * 6).decode()
    assert not _gesperrt(praefix + leer[:20] + falte + leer[20:], (b,))


@pytest.mark.parametrize("b", ["BeispieltextX", "harmloses Beispiel ä/+?", "Beispiel"])
@pytest.mark.parametrize("kodierer", [base64.b64encode, base64.urlsafe_b64encode])
def test_c2e_padding_am_stromende_in_jeder_lage(b: str, kodierer: Callable[[bytes], bytes]) -> None:
    """Codex C2d-Nachtrag 2: Endet der Strom direkt nach dem Wert, tragen die Endfenster das
    Padding, auch bei Byteversatz 1 und 2."""
    v = b.encode()
    for davor in _DAVOR:
        strom = kodierer(davor + v).decode()
        auswahl = [strom[-K:]] + ([strom[-K - 1 : -1]] if strom.endswith("==") else [])
        for fenster in auswahl:
            if "=" not in fenster or strom.index(fenster) < 8 * len(davor) // 6:
                continue  # ohne Padding: schon C2d; vor dem Wert: kein Fenster des Werts
            assert _gesperrt(fenster, (b,)), (davor, fenster)
            assert fenster not in schwaerzen(f"daten: {fenster}", bekannt=(b,))


def test_c2e_gemischte_hexschreibung_sperrt_und_wird_geschwaerzt() -> None:
    """Codex C2d-Nachtrag 6: alle 16 Schreibungen der vier Hexbuchstaben eines 12-Fensters."""
    w = "ä" * 8
    stueck = quote(w)[:K]
    assert stueck == "%C3%A4%C3%A4"
    stellen = [i for i, z in enumerate(stueck) if z in "CA"]
    for maske in range(16):
        s = "".join(
            z.lower() if i in stellen and maske >> stellen.index(i) & 1 else z
            for i, z in enumerate(stueck)
        )
        text = f"vor {s} nach"
        assert _gesperrt(text, (w,)), s
        assert not _gesperrt(schwaerzen(text, bekannt=(w,)), (w,)), s


def test_c2e_zwei_harmlose_codezeilen_sperren_nicht() -> None:
    """Codex C2d-Nachtrag 7: Die Normalform läuft nur gegen Base64-artige Formen, Klartext wird
    nicht über Zeilen zusammengezogen."""
    b = ("Ergebnisdrucken", "Ergebnisdrucken ä")  # der zweite auch mit Prozentform
    zeilen = ["wert = berechnetesErgebnis", "drucken(wert)"]
    text = "\n".join(zeilen)
    assert [_gesperrt(z, b) for z in zeilen] == [False, False]
    assert not _gesperrt(text, b)
    assert schwaerzen(text, bekannt=b) == text


def test_c2e_ueberlappende_volltreffer_einer_langen_form() -> None:
    """Codex C2d-Nachtrag 8: Eine Form, deren Fenster alle Stücke sind, sucht `schwaerzen` nicht
    noch einmal als Ganzes. Das Ergebnis bleibt gleich."""
    w = "ab" * 40
    gesucht: list[str] = []

    class Zaehler(str):
        def find(self, sub: str, *bereich: Any) -> int:
            gesucht.append(sub)
            return super().find(sub, *bereich)

    text = Zaehler("x " + "ab" * 300 + " y")
    assert schwaerzen(text, bekannt=(w,)) == f"x {GESCHWAERZT} y"
    assert w not in gesucht  # Kalt-Review C2e: die Mutante ohne Überspringen fällt hier


# --- C2f: Codex zu C2e (1ac59c4), Leitstand 15.12.: Funde nur hinzu -----------------------------

W_C2F = "ab>cd>efg"  # Base64 `YWI+Y2Q+ZWZn`, URL-safe `YWI-Y2Q-ZWZn` (Codex C2e)


def test_c2f_codex1_datenplus_am_zeilenanfang() -> None:
    """Codex C2e 1 (Rückschritt gegenüber 7205abf): Beide Zeilen beginnen mit `+`, das zweite
    gehört zum Base64-Wert."""
    text = "+xxxxxxxxxxxxxxxYWI+Y2Q\n+ZWZn"
    assert base64.b64decode(text).endswith(W_C2F.encode())
    assert _gesperrt(text, (W_C2F,))
    geschwaerzt = schwaerzen(text, bekannt=(W_C2F,))
    assert geschwaerzt != text
    assert not _gesperrt(geschwaerzt, (W_C2F,))


def test_c2f_codex2_schwaerzung_kippt_keinen_praefix() -> None:
    """Codex C2e 2: Die Schwärzung ersetzt den Anfang der vorigen Zeile. Ein Entscheid aus dem
    Zeilenanfang kippte dann am Ausgang (Leitstand (ii): kein Entscheid mehr, A1041). Schon
    serialisiert schwärzt `schwaerzen` den Wert samt Maske ganz (A1164 dritte Fassung), der
    Ausgang ist danach frei."""
    bekannt = ("-Vorspann", W_C2F)
    serialisiert = kommentar._serialisieren({"patch": "-Vorspann YWI-Y2Q\n--ZWZn"})
    assert _gesperrt(serialisiert, (W_C2F,))
    geschwaerzt = schwaerzen(serialisiert, bekannt=bekannt)
    assert geschwaerzt == f'{{"patch":"{GESCHWAERZT} {GESCHWAERZT}"}}'
    assert not _gesperrt(geschwaerzt, bekannt)


def test_c2f_codex3_anfuehrungszeichen_in_der_diffzeile() -> None:
    """Codex C2e 3: Ein `"` im Inhalt einer Diffzeile ist kein Zeilenanfang."""
    text = '+satz = "YWI+Y2\n+Q+ZWZn'
    assert _gesperrt(text, (W_C2F,))
    assert _gesperrt(json.dumps({"patch": text}), (W_C2F,))
    assert not _gesperrt(schwaerzen(text, bekannt=(W_C2F,)), (W_C2F,))


def test_c2f_m17_prozentform_ohne_bruchstueck() -> None:
    """Leitstand (a) zu M17, Codex C2e 5: Vergleich mit dem VOLLSTÄNDIGEN Ersatz. Mit den langen
    Prozentformen in `norm_gedeckt` bliebe `jklmnop` bzw. `abcde` stehen."""
    assert schwaerzen("%C3%a4abcdefgh\nijklmnop", bekannt=("äabcdefghijklmnop",)) == GESCHWAERZT
    assert schwaerzen("abcdefgh\nijklmnop%c3%A4", bekannt=("abcdefghijklmnopä",)) == GESCHWAERZT


def test_c2f_schwaerzung_sucht_auf_dem_ungeschwaerzten_text() -> None:
    """Leitstand (ii), A1041: Alle bekannten Spannen, auch die der Normalform, entstehen auf dem
    Eingangstext. Auf dem nach dem ersten Wert geschwärzten Text fände sich der zweite nicht mehr,
    `+ZWZn` bliebe stehen."""
    text = "Vorspann YWI+Y2Q\n+ZWZn"
    assert schwaerzen(text, bekannt=("Vorspann YWI+Y2Q", W_C2F)) == GESCHWAERZT


def test_c2f_rohform_bleibt_neben_der_normalform() -> None:
    """Leitstand (i): Die Rohform wird weiter geprüft. Jedes 12-Fenster dieses Werts läuft über
    den Umbruch. Das Skelett streicht ihn samt `+` und trägt keines, gesperrt wird trotzdem."""
    b = "abcdefgh\n+ijklmnop"
    text = f"vor {b} nach"
    assert _skel_sicht(text) == "vor abcdefghijklmnop nach"
    assert _gesperrt(text, (b,))
    assert schwaerzen(text, bekannt=(b,)) == f"vor {GESCHWAERZT} nach"


def test_c2f_gemischte_falte_wie_c2e() -> None:
    """Plan-Review C2f 1 (A1048): Die erste Folgezeile beginnt mit einem Datenzeichen `+`, die
    zweite mit einem Präfix. E31: Das Skelett trägt den Wert ohne `+` und ohne den Entscheid von
    C2e, gesperrt und geschwärzt wird er wie zuvor."""
    text = "YWI\n+Y\n+2Q+ZWZn"
    assert "YWI+Y2Q+ZWZn".replace("+", "") in _skel_sicht(text)
    assert _gesperrt(text, (W_C2F,))
    assert schwaerzen(text, bekannt=(W_C2F,)) == GESCHWAERZT


_TEILE_C2F = ["\n", "\r\n", "\\n", "\\r\\n", "\n+", "\n-", '\n"', "\n> ", '"', "+", "-", MASKE]


@given(b=st.one_of(WERTE, WERTE_KURZ), data=st.data())
def test_c2f_funde_nur_hinzu(b: str, data: st.DataObject) -> None:
    """Leitstand (iii), ohne `assume(MASKE not in x)`: Was die Rohprüfung findet, findet auch die
    ganze Prüfung. `ausgang_pruefen` sperrt, wenn die Rohsichten treffen, und die Spannen von
    `schwaerzen` decken jede Rohspanne (A1044)."""
    formen = sorted(_formen(b))
    ausschnitt = st.sampled_from(formen).flatmap(
        lambda f: st.tuples(st.integers(0, len(f)), st.integers(0, len(f))).map(
            lambda ij: f[min(ij) : max(ij)]
        )
    )
    teile = data.draw(
        st.lists(
            st.one_of(
                st.text(alphabet=_fuell(b), max_size=8),
                st.sampled_from(formen),
                ausschnitt,
                st.sampled_from(_TEILE_C2F),
            )
        )
    )
    x = "".join(teile)
    menge = geheimnisse._pruefmenge(tuple(sorted(nutzbar((b,)))), geheimnisse.RAHMENZEILEN)
    rohsichten = {x, x.replace(MASKE, "-")}
    if any(geheimnisse._trifft(s, menge.stuecke, menge.ganze) for s in rohsichten):
        assert _gesperrt(x, (b,))
    roh = (set(geheimnisse._formen(b)), menge.stuecke, menge.gedeckt)
    norm = (set(geheimnisse._normformen(b)), menge.norm_stuecke, menge.norm_gedeckt)
    # A1048: Was die Normalform von C2e (b2c9ca4) fand, findet C2f weiter.
    c2e = _lesart_c2e(x.replace(MASKE, "-"))
    if geheimnisse._trifft(c2e, menge.norm_stuecke, menge.norm_ganze):
        assert _gesperrt(x, (b,))
    roh_stellen = {i for a, e, _ in geheimnisse._direkte_spannen(x, *roh) for i in range(a, e)}
    alle = {i for a, e, _ in geheimnisse._bekannte_spannen(x, roh, norm) for i in range(a, e)}
    assert roh_stellen <= alle


def _gefaltet(f: str, schnitte: list[int], praefix: str, umbruch: str, vorspann: str) -> str:
    """`f` an den Schnitten in Zeilen geteilt, jede Folgezeile mit demselben Präfix."""
    rand = len(f.rstrip("="))  # ein `=` ist kein Base64-Zeichen vor einer Falte
    stellen = sorted({1 + s % (rand - 1) for s in schnitte}) if rand > 1 else []
    zeilen = [f[a:e] for a, e in itertools.pairwise([0, *stellen, len(f)])]
    return vorspann + (umbruch + praefix).join(zeilen)


_B64_WERT = WERTE.flatmap(
    lambda b: st.tuples(st.just(b), st.sampled_from(sorted(_base64_formen(b))))
)
_VORSPANN = st.lists(
    st.sampled_from(['"', "+", "-", " ", MASKE, GESCHWAERZT, *FREMD[:3]]), max_size=5
).map("".join)


@example(  # Codex C2e 1: ein Datenzeichen `+` am Zeilenanfang, kein Diff
    bf=(W_C2F, "YWI+Y2Q+ZWZn"),
    schnitte=[6],
    praefix="",
    umbruch="\n",
    vorspann="+" + "x" * 15,
    serialisiert=False,
)
@example(  # Codex C2e 2: das Präfix der vorigen Zeile ist geschwärzt, der Diff serialisiert
    bf=(W_C2F, "YWI-Y2Q-ZWZn"),
    schnitte=[6],
    praefix="-",
    umbruch="\n",
    vorspann=GESCHWAERZT + " ",
    serialisiert=True,
)
@example(  # Codex C2e 3: `"` im Inhalt der Diffzeile
    bf=(W_C2F, "YWI+Y2Q+ZWZn"),
    schnitte=[5],
    praefix="+",
    umbruch="\n",
    vorspann='+satz = "',
    serialisiert=False,
)
@given(
    bf=_B64_WERT,
    schnitte=st.lists(st.integers(0, 200), max_size=4),
    praefix=st.sampled_from(["", "+", "-", " ", "> "]),
    umbruch=st.sampled_from(["\n", "\r\n", "\\n", "\\r\\n"]),
    vorspann=_VORSPANN,
    serialisiert=st.booleans(),
)
def test_c2f_gefalteter_wert_wird_gefunden(
    bf: tuple[str, str],
    schnitte: list[int],
    praefix: str,
    umbruch: str,
    vorspann: str,
    serialisiert: bool,
) -> None:
    """Leitstand (iii): Sperrt eine Base64-Form allein, sperrt sie auch gefaltet, mit einheitlichem
    Zeilenpräfix (Diff, Kontext, Zitat oder keins), nach beliebigem Vorspann aus `"`, `+`, `-`,
    Maske und Ersatzwort, auch serialisiert wie der Maschinenblock. Die Beispiele sind die drei
    Gegenproben von Codex, so ist der Test vor C2f sicher rot."""
    b, f = bf
    assume(not (serialisiert and umbruch.startswith("\\")))  # doppelt maskiert, kein Ausgang
    assert _gesperrt(f, (b,))
    text = _gefaltet(f, schnitte, praefix, umbruch, vorspann)
    if serialisiert:
        text = kommentar._serialisieren({"patch": text})
    assert _gesperrt(text, (b,)), text


# --- C2g: Codex zu C2f (8725d14), Leitstand 15.12.: Netz über die Rohspannen --------------------


def test_c2g_codex1_rohspanne_unersetzt() -> None:
    """Codex C2f 1 (Rückschritt gegenüber b2c9ca4): Die Schwärzung des ersten Werts ändert den
    Zeilenanfang, von dem die dritte Lesart abhängt. Ein Rescan der Ausgabe fand den zweiten Wert
    nicht mehr. Das Netz entscheidet über die Spannen des ROHEN Texts (Leitstand (1), A1075): Die
    Folge sperrt, oder sie schwärzt den zweiten Wert vollständig."""
    bekannt = ("abcdefgh", W_C2F)
    x = kommentar._serialisieren({"patch": "YWJjZGVm\n-Z2g= YWI\n--Y\n2Q\n-ZWZn"})
    assert _gesperrt(x, (W_C2F,))
    try:
        y = schwaerzen_und_pruefen(x, bekannt=bekannt)
    except AusgangGesperrt:
        return
    assert "YWI" not in y and "ZWZn" not in y, y


def test_c2g_ersetzt_gibt_frei(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ist jede Rohspanne ersetzt, gibt die Folge die Schwärzung zurück, ohne Fund den Text."""
    b = ("abcdefghij",)
    assert schwaerzen_und_pruefen("vor abcdefghij nach", bekannt=b) == f"vor {GESCHWAERZT} nach"
    assert schwaerzen_und_pruefen("nichts davon", bekannt=b) == "nichts davon"
    with pytest.raises(TypeError):
        schwaerzen_und_pruefen("x", bekannt="abcdefghij")
    # Plan-Review C2g 4: Ein Generator wird nur einmal gelesen, das Netz bleibt nicht leer.
    x = kommentar._serialisieren({"patch": "YWJjZGVm\n-Z2g= YWI\n--Y\n2Q\n-ZWZn"})
    echt = geheimnisse._netzspannen
    netze: list[int] = []

    def netz_merken(text: str, menge: Any) -> Any:
        netz = echt(text, menge)
        netze.append(len(netz))
        return netz

    monkeypatch.setattr(geheimnisse, "_netzspannen", netz_merken)
    assert (
        schwaerzen_und_pruefen(x, bekannt=(w for w in ("abcdefgh", W_C2F)))
        == f'{{"patch":"{GESCHWAERZT} {GESCHWAERZT}"}}'
    )
    assert netze and all(n > 0 for n in netze), netze  # ohne `tuple(bekannt)` bliebe das Netz leer
    assert _gesperrt(x, ("abcdefgh", W_C2F))


def test_c2g_falte_direkt_hinter_dem_wert() -> None:
    """Plan-Review C2g 2: Eine Netzspanne der Normsicht endet hinter ihrem letzten Zeichen, ohne
    die folgende Falte. Sonst sperrte ein richtig geschwärzter Text."""
    text = "YWI+Y2Q\n+ZWZn\n+zz"
    assert _gesperrt(text, (W_C2F,))
    assert schwaerzen_und_pruefen(text, bekannt=(W_C2F,)) == f"{GESCHWAERZT}\n+zz"


def test_c2g_schluesselblock_mit_umbruch(monkeypatch: pytest.MonkeyPatch) -> None:
    """Plan-Review C2g 1: In der Lesart „Präfix“ wird `\\n-----END` zur Falte, und ein Block
    reichte in der Normsicht bis zum Textende. Dort zählt nur der Kopf, der Block bleibt
    geschwärzt und frei. Die harmlosen Muster aus dem Prüfkörper stehen für `_PEM_BLOCK` und
    `_PEM_KOPF` (wie `test_schluesselblock_sperrt_ohne_bekannte_werte`, Lauf 1 C2g)."""
    block = re.compile(rf"{re.escape(KOPF)}.*?(?:{re.escape(ENDE)}|\Z)", re.DOTALL)
    monkeypatch.setattr(geheimnisse, "_PEM_BLOCK", block)
    monkeypatch.setattr(geheimnisse, "_PEM_KOPF", re.compile(re.escape(KOPF)))
    assert schwaerzen_und_pruefen(SCHLUESSEL_TEXT + "\n", bekannt=()) == GESCHWAERZT + "\n"
    assert schwaerzen_und_pruefen(f"vor\n{SCHLUESSEL_TEXT}\nmehr", bekannt=()) == (
        f"vor\n{GESCHWAERZT}\nmehr"
    )


def test_c2g_gedeckt() -> None:
    """Angrenzende Ersatzspannen decken gemeinsam, eine Teilüberdeckung deckt nicht."""
    gedeckt = geheimnisse._gedeckt
    assert gedeckt([], [])
    assert gedeckt([(2, 8, "bekannt")], [(0, 5, "bekannt"), (5, 9, "block")])
    assert not gedeckt([(2, 8, "bekannt")], [(0, 5, "bekannt"), (6, 9, "bekannt")])
    assert not gedeckt([(2, 8, "bekannt")], [(3, 9, "bekannt")])
    assert not gedeckt([(2, 8, "bekannt")], [(0, 7, "bekannt")])
    assert not gedeckt([(2, 8, "bekannt")], [])


def _gemischt_gefaltet(f: str, falten: list[tuple[int, str, str]]) -> str:
    """`f` an den Stellen der Falten geteilt, jede Falte mit eigenem Umbruch und Präfix."""
    rand = len(f.rstrip("="))
    stellen: dict[int, str] = {}
    for s, umbruch, praefix in falten if rand > 1 else ():
        stellen.setdefault(1 + s % (rand - 1), umbruch + praefix)
    teile: list[str] = []
    ab = 0
    for stelle, falte in sorted(stellen.items()):
        teile += [f[ab:stelle], falte]
        ab = stelle
    return "".join(teile) + f[ab:]


_PRAEFIXE_C2G = ["", "+", "-", "--", '"', " ", "> "]


# --- E31: Skelett, eine Sicht ohne Entscheid (V-18, Teil 2: Netz und Senke, hinzu) ------------

# Codex C2g-1: Falten mit gemischten Präfixen, keine der drei Lesarten trifft den Wert.
_C2G1 = kommentar._serialisieren({"patch": "YWI+\n+Y2Q+WFla rest\nneutral YWI\n++Y\n2Q\n+ZWZn"})
_C2G1_WERTE = ("ab>cd>XYZ", r"rest\nneutral", W_C2F)
# Dieselbe Folge mit URL-safe-Base64: Die Falten tragen `-` statt `+`.
_C2G1_URL = kommentar._serialisieren({"patch": "YWI-\n-Y2Q-WFla rest\nneutral YWI\n--Y\n2Q\n-ZWZn"})


@pytest.mark.parametrize("teil", ["netz", "folge", "senke"])
def test_e31_codex_c2g1(teil: str) -> None:
    """T1 (Plan Z.47, Einarbeitung 3): Das Netz sperrt, die Folge sperrt oder lässt keinen Rest,
    und die Senke allein schwärzt beide Reste. Kein Teil hängt an einer Lesart."""
    if teil == "netz":
        assert _gesperrt(_C2G1, (W_C2F,))
    elif teil == "folge":
        try:
            y = schwaerzen_und_pruefen(_C2G1, bekannt=_C2G1_WERTE)
        except AusgangGesperrt:
            return
        assert "YWI" not in y and "ZWZn" not in y, y
    else:
        aus = schwaerzen(_C2G1, bekannt=_C2G1_WERTE)
        assert "YWI" not in aus and "ZWZn" not in aus, aus


# --- E31: T3, das Orakel über alle Lesarten (Plan Z.49–56, A1446) ----------------------------


def _zerlegen_h(text: str) -> tuple[list[list[int]], list[list[int]], list[bool]]:
    """Wie `_lesart`, aber ohne Entscheid, Zeichen für Zeichen und ohne Kern: der Text in die
    festen Stücke zwischen den Falten mit Präfix, und je solche Falte das, was bleibt, wenn ihr
    `+`/`-` Datenzeichen ist (das Zeichen samt Leerraum dahinter). Jede andere Falte fällt ganz
    weg, `\\/` wird `/`. Es gibt ein Stück mehr als Falten. Stücke und Reste sind Stellen im
    Text, `/` aus `\\/` an der Stelle des `/` (C2g, wie der Kern)."""
    stuecke: list[list[int]] = []
    bleibt: list[list[int]] = []
    c2e: list[bool] = []  # je Falte mit Präfix: lässt C2e das `+`/`-` stehen (vorige Zeile anders)
    fest: list[int] = []
    i = 0

    def weiter(k: int) -> int | None:
        while k < len(text) and text[k] in " \t>":
            k += 1
        ok = k < len(text) and (text[k] in _B64 | {"="} or text.startswith("\\/", k))
        return k if ok else None

    while i < len(text):
        umbruch = next((u for u in _UMBRUECHE if text.startswith(u, i)), None)
        maske = i >= 2 and text[i - 2] == "\\" and text[i - 1].isascii() and text[i - 1].isalnum()
        if umbruch and i and text[i - 1] in _B64 and not maske:
            j = i + len(umbruch)
            k = weiter(j + 1) if j < len(text) and text[j] in "+-" else None
            if k is not None:  # Falte mit Präfix: weg, oder `+`/`-` und Leerraum bleiben stehen
                zeile = max(  # Anfang der vorigen Zeile, wie `zeilenanfang` in `_lesart_c2e`
                    (q + 1 for q in range(i) if text[q] in '\n"' or text[q - 1 : q + 1] == "\\n"),
                    default=0,
                )
                c2e.append(text[zeile] != text[j])
                stuecke.append(fest)
                bleibt.append(list(range(j, k)))
                fest = []
                i = k
                continue
            k = weiter(j)
            if k is not None:
                i = k
                continue
        if text.startswith("\\/", i):
            fest.append(i + 1)
            i += 2
            continue
        fest.append(i)
        i += 1
    stuecke.append(fest)
    return stuecke, bleibt, c2e


def _lesarten_h(text: str) -> Iterator[tuple[str, list[int]]]:
    """Alle Lesarten von `text` mit der Stelle jedes Zeichens im Text: je Falte mit Präfix die
    Wahl „Präfix weg“ oder „Präfix bleibt“, alle 2^m, zuletzt `%XX` klein (wie `_lesart`, ohne
    den Kern). Die drei Lesarten von `_normalformen` sind darin enthalten, auch die von C2e (je
    Falte ein Entscheid). Ab sieben solchen Falten nur diese drei, nichts wird verworfen (A1479)."""
    stuecke, bleibt, c2e = _zerlegen_h(text)
    n = len(bleibt)
    alle = [(False,) * n, (True,) * n, tuple(c2e)]
    for wahl in alle if n > 6 else itertools.product((False, True), repeat=n):
        her = list(stuecke[0])
        for stueck, p, b in zip(stuecke[1:], bleibt, wahl, strict=True):
            her += (p if b else []) + stueck
        lesart = "".join(text[s] for s in her)
        yield re.sub("%[0-9A-Fa-f]{2}", lambda m: m.group().lower(), lesart), her


def _funde(teile: Iterable[str]) -> Callable[[str], list[tuple[int, int]]]:
    """Alle Fundstellen der Teile in einem Text. Gesucht wird über die Längen der Teile (Fenster
    des Texts), nicht Teil für Teil: Die Mengen haben Tausende Teile."""
    menge = frozenset(teile)
    laengen = sorted({len(t) for t in menge})
    return lambda text: [
        (i, i + n) for n in laengen for i in range(len(text) - n + 1) if text[i : i + n] in menge
    ]


def _sucher(teile: Iterable[str]) -> Callable[[str], bool]:
    """Steht einer der Teile in einem Text?"""
    funde = _funde(teile)
    return lambda text: bool(funde(text))


def _in_lesart(sucher: Callable[[str], bool], text: str) -> bool:
    """Trifft `sucher` in einer Lesart von `text` oder seiner entmaskierten Sicht?"""
    return any(
        sucher(lesart)
        for sicht in dict.fromkeys((text, text.replace(MASKE, "-")))
        for lesart, _ in _lesarten_h(sicht)
    )


def _normmenge(werte: tuple[str, ...]) -> set[str]:
    """Die Normteile mit mindestens 8 Skelettzeichen (A1448: kürzere prüft W1, nicht T3)."""
    return {t for b in werte for t in _norm_teile(b) if len(_skel(t)) >= 8}


def _normteile_ab_8(werte: tuple[str, ...]) -> Callable[[str], bool]:
    return _sucher(_normmenge(werte))


def _rohmenge(werte: tuple[str, ...]) -> set[str]:
    """K-Stücke, ganze Formen und Randfenster der Werte."""
    return {s for b in werte for f in _formen(b) for s in (*_stuecke(f), f, *_randfenster(b))}


def _orakelspannen(x: str, w: tuple[str, ...]) -> list[tuple[int, int]]:
    """Die Spannen von `x`, die der Kern ersetzen muss (Regel 6, wie früher `assert not offen` in
    `test_c2g_kein_rohfund_bleibt_unersetzt`, bis 4e35a28, aber ohne Kern): Rohteile in `x` und
    in der entmaskierten Sicht, Normteile in allen Lesarten der entmaskierten Sicht, in den drei
    alten Lesarten auch die unter 8 Skelettzeichen (B2), jede über die Stellen zurück in `x`."""
    roh, norm = _funde(_rohmenge(w)), _funde(_normmenge(w))
    norm_alle = _funde({t for b in w for t in _norm_teile(b)})
    sicht = x.replace(MASKE, "-")
    alte = {_lesart(sicht, True), _lesart(sicht, False), _lesart_c2e(sicht)}
    anfang: list[int] = []  # je Zeichen der entmaskierten Sicht seine Stelle in x, dazu das Ende
    i = 0
    while i < len(x):
        anfang.append(i)
        i += len(MASKE) if x.startswith(MASKE, i) else 1
    anfang.append(len(x))
    spannen = roh(x) + [(anfang[a], anfang[e]) for a, e in roh(sicht)]
    for lesart, her in _lesarten_h(sicht):
        suche = norm_alle if lesart in alte else norm
        spannen += [(anfang[her[a]], anfang[her[e - 1] + 1]) for a, e in suche(lesart)]
    return spannen


def _ganz_ersetzt(x: str, aus: str, spannen: list[tuple[int, int]]) -> str:
    """Entsteht `aus` aus `x`, indem Stücke durch `GESCHWAERZT` ersetzt werden, und wie liegen
    die stehengebliebenen Stücke zu den Spannen? Die Zuordnung ist nicht eindeutig (ein
    stehengebliebenes Stück kann auch in einer ersetzten Stelle stehen), das Urteil gilt für ALLE
    (B1): `frei`, wenn keine Zuordnung ein Zeichen einer Spanne trägt, `getroffen`, wenn jede es
    tut oder keine möglich ist, sonst `mehrdeutig`."""
    stuecke = aus.split(GESCHWAERZT)
    verboten = {p for a, e in spannen for p in range(a, e)}

    def trifft(von: int, stueck: str) -> bool:
        return not verboten.isdisjoint(range(von, von + len(stueck)))

    if len(stuecke) == 1:
        urteile = {trifft(0, aus)} if x == aus else set()
    else:  # je Zuordnung: wo das letzte Stück endet, und ob ein Stück eine Spanne trifft
        erstes = stuecke[0]
        zuordnungen = {(len(erstes), trifft(0, erstes))} if x.startswith(erstes) else set()
        for stueck in stuecke[1:-1]:  # jede ersetzte Stelle ist mindestens ein Zeichen lang
            orte = [v for v in range(len(x) + 1) if x.startswith(stueck, v)]
            zuordnungen = {
                (v + len(stueck), t or trifft(v, stueck))
                for ende, t in zuordnungen
                for v in orte
                if v > ende
            }
        letztes = len(x) - len(stuecke[-1])
        urteile = {
            t or trifft(letztes, stuecke[-1])
            for ende, t in zuordnungen
            if letztes > ende and x.startswith(stuecke[-1], letztes)
        }
    if False not in urteile:
        return "getroffen"
    return "mehrdeutig" if True in urteile else "frei"


def _keine_lesart_gibt_frei(x: str, w: tuple[str, ...]) -> None:
    """T3 (Plan Z.49-56), nur E31, mit den Ersatzspannen des Kerns.
    Netz, je Wert (B1): Steht in einer Lesart von `x` oder seiner entmaskierten Sicht ein
    Normteil des Werts, sperrt `_gesperrt` mit diesem Wert allein. Senke: In keiner Lesart der
    Schwärzung und seiner entmaskierten Sicht steht ein Normteil, und in keiner der beiden Sichten
    ein Rohteil. Folge: `schwaerzen_und_pruefen` gibt die Schwärzung zurück oder sperrt. Sperrt
    sie, muss die Schwärzung sperren: Das Orakel findet in ihr nach der Senke nichts, eine Sperre
    ohne Grund wäre keine (wie C2g, Plan-Review 3). Gibt sie die Schwärzung zurück, ist jede
    Orakelspanne von `x` durch die Ersatzspannen des Kerns gedeckt (B3, wie in c2g).
    Nur bei voller Deckung darf eine mehrdeutige Zuordnung ohne Urteil bleiben (B1)."""
    for b in w:
        if _in_lesart(_normteile_ab_8((b,)), x):
            assert _gesperrt(x, (b,)), (x, b)
    aus, ersetzt = geheimnisse._schwaerzen(x, w, False)
    assert aus == schwaerzen(x, bekannt=w)
    assert not _in_lesart(_normteile_ab_8(w), aus), aus
    roh = _sucher(_rohmenge(w))
    assert not any(roh(sicht) for sicht in (aus, aus.replace(MASKE, "-"))), aus
    try:
        y = schwaerzen_und_pruefen(x, bekannt=w)
    except AusgangGesperrt:
        assert _gesperrt(aus, w), x
        return
    assert y == aus
    orakel = _orakelspannen(x, w)
    belegt: list[tuple[int, int]] = []
    for a, e, _ in ersetzt:
        if belegt and a <= belegt[-1][1]:
            belegt[-1] = (belegt[-1][0], max(belegt[-1][1], e))
        else:
            belegt.append((a, e))
    offen = [(a, e) for a, e in orakel if not any(v <= a and e <= b for v, b in belegt)]
    urteil = _ganz_ersetzt(x, aus, orakel)
    assert not offen, (x, offen, urteil)
    if urteil == "mehrdeutig":  # B1: sichtbar als Ereignis in den Statistiken, nicht als „frei“
        event("ganz_ersetzt mehrdeutig")
        reject()
    assert urteil == "frei", (x, aus, urteil)


@st.composite
def _t3_eingaben(draw: st.DrawFn) -> tuple[tuple[str, ...], str]:
    """Mehrere Werte und ein Text aus ihren Formen: gemischte Falten und Präfixe (`+`, `-`, `"`,
    `> `, Maske) über den Produktserialisierer. Der Generator ist der von C2g (A1077)."""
    w = tuple(draw(st.lists(WERTE, min_size=2, max_size=4, unique=True)))
    for b in w:
        _fuell(b)
    formen = sorted({f for b in w for f in _formen(b)})
    b64 = sorted({f for b in w for f in _base64_formen(b)})
    falte = st.tuples(
        st.integers(0, 200), st.sampled_from(["\n", "\r\n"]), st.sampled_from(_PRAEFIXE_C2G)
    )
    gefaltet = st.tuples(st.sampled_from(b64), st.lists(falte, max_size=4)).map(
        lambda t: _gemischt_gefaltet(*t)
    )
    ausschnitt = st.sampled_from(formen).flatmap(
        lambda f: st.tuples(st.integers(0, len(f)), st.integers(0, len(f))).map(
            lambda ij: f[min(ij) : max(ij)]
        )
    )
    teile = draw(
        st.lists(
            st.one_of(
                st.text(alphabet=FREMD, max_size=6),
                st.sampled_from(formen),
                ausschnitt,
                gefaltet,
                st.sampled_from(["\n", "\n-", "\n+", "--", '"', " "]),
            ),
            min_size=1,
            max_size=8,
        )
    )
    return w, kommentar._serialisieren({"patch": "".join(teile)})


# Ein Normteil über zwei Zitatzeilen: Die erste Zeile beginnt mit `> ` und ist keine Falte, die
# zweite ist die Falte. Kein Normteil enthält Leerzeichen, Tab oder `>`, das `> ` stört nicht
# (Kern, E31). Ein Rohwert über zwei Zitatzeilen ist KEIN Normteil: Klartext wird nicht
# zusammengezogen.
_ZITAT_W = "abcxyz0189abc/x"
_ZITAT_TEILE = {"base64": "YWJjeHl6MDE4OWFiYy94", "prozent": "abcxyz0189abc%2fx"}


def _zitat(teil: str) -> str:
    mitte = len(teil) // 2
    return "> " + teil[:mitte] + "\n> " + teil[mitte:]


@example(fest=True, eingaben=(_C2G1_WERTE, _C2G1))
@example(fest=True, eingaben=(_C2G1_WERTE, _C2G1_URL))
@example(fest=True, eingaben=((_ZITAT_W,), _zitat(_ZITAT_TEILE["base64"])))
@example(fest=True, eingaben=((_ZITAT_W,), _zitat(_ZITAT_TEILE["prozent"])))
@example(fest=True, eingaben=((_ZITAT_W,), "> YWJjeH\n> l6MDE4OWFiYy94"))  # bisheriger Schnitt
@example(fest=True, eingaben=((_ZITAT_W,), "> abcxyz\n> 0189abc%2fx"))
@example(  # F2-B2: Normteile unter 8 Skelettzeichen, fester Träger (nicht vom Erzeuger abhängig)
    fest=True,
    eingaben=(("\u00e4" + " " * 11,), kommentar._serialisieren({"patch": "%c3%a4+++\n+++++++"})),
)
@example(  # F3: Ein offenes x an Stelle 22 darf nicht als mehrdeutig entfallen.
    fest=True,
    eingaben=(
        ("xxxxxxxxxxxyx", "abcxyz0189/x", "++++++++++++"),
        kommentar._serialisieren({"patch": "xxxxxxxxxxxyxabcxyz+0189%2fx"}),
    ),
)
@example(  # A1698, Review: `-+-` am Rand ist quote_plus der Klartextzeichen `- -` des Werts.
    fest=True,
    eingaben=(
        ("- -ab-cx\u00e4\u00e4\u00e4\u00e4",),
        kommentar._serialisieren({"patch": " -+-ab\n-cx%c\n+3%a4%c3%a4%c3%a4%c3%a4"}),
    ),
)
@example(  # A1698, Review 2: Faltenpräfix fällt weg, das `+` kommt aus einem L weiter außen
    fest=True,
    eingaben=(("a0~0~~~a~00~0",), "QQ+\n-MH5\n+fmF+MDBQQ"),
)
@example(  # A1698, Review 2: dasselbe hinten
    fest=True,
    eingaben=(("aa~a~a~00~~~~~a",), "QQfmF\n+YX4wMH5\n-+QQ"),
)
@example(  # A1698, Review 2: dasselbe URL-safe
    fest=True,
    eingaben=(("a0~~aa~a~~~0~aa~a",), "QQ-\n+fjB\n-YWF-YQ=QQ"),
)
@example(  # A1698, Review 2: dasselbe serialisiert (Masken)
    fest=True,
    eingaben=(
        ("a0~~aa~a~~~0~aa~a",),
        kommentar._serialisieren({"patch": "QQ--\n+fjB\n-YWF-YQ=QQ"}),
    ),
)
@example(  # A1698, Review 2: ganze Prozentform als Randschlüssel
    fest=True,
    eingaben=(("- -abcdefghi\u00e4",), "Q-\n+-abcdef\n-ghi%c3%a4"),
)
@example(  # A1698, Review 2: Rand hinten
    fest=True,
    eingaben=(("~a~aaaa0~0a000~~",), "QQMH4w\n+YTAwMH5\n+Z"),
)
@example(  # A1698, Review 3: Präfix mit Leerraum hinten fällt weg, das `+` danach gehört zum Wert
    fest=True,
    eingaben=(("\u00e4bcdefg-h ",), "%c3%a4bcdefg\n-h\n+  +"),
)
@example(  # A1698, Review 3: dasselbe mit Base64
    fest=True,
    eingaben=(("2wxfogo4mvn4\u00fe\u00fea4\u07fe",), "J3eGZvZ280bXZuNMO\n+w75hNN\n-  ++"),
)
@example(  # A1698, Review 4: ganze Prozentform nur in gemischter Lesart
    fest=True,
    eingaben=(("\u00e4abcdefghijk lmn",), "%c3%a4abc\n+defghijk\n+lmn"),
)
@example(  # A1698, Review 4: dasselbe mit `+` am Ende der Form
    fest=True,
    eingaben=(("\u00e4abcdefghij ",), "%c3%a4abc\n+defghij\n+Q"),
)
@given(fest=st.just(False), eingaben=_t3_eingaben())
def test_e31_keine_lesart_gibt_frei(fest: bool, eingaben: tuple[tuple[str, ...], str]) -> None:
    """T3 (Leitstand 16.12.): Kein Teil hängt an einer Lesart. Das Netz sperrt, wenn irgendeine
    Lesart einen Normteil trägt, die Senke lässt in keiner einen stehen, die Folge gibt die
    Schwärzung zurück oder sperrt mit Grund."""
    w, x = eingaben
    try:
        _keine_lesart_gibt_frei(x, w)
    except UnsatisfiedAssumption as fehler:
        # Nur der Erzeuger darf Faelle durch assume oder reject verlieren.
        if fest:
            raise AssertionError(("Festfall verworfen", x)) from fehler
        raise


def test_e31_rand_plus_gemischte_lesart() -> None:
    """A1698 (Hypothesis-Fund der Abnahme vom 27.12.2026): In der gemischten Lesart „Präfix der
    ersten Falte bleibt, der zweiten nicht“ steht `+MDAwMDAwMDA`, Base64 mit Versatz 2 eines
    Werts; das `+` ist ein Zeichen der Form. Der Kern ersetzt es mit (vorher blieb es stehen).
    Alle Prüfungen von T3 bis zur Deckung laufen hier; das Urteil über die stehengebliebenen
    Stücke ist `mehrdeutig` (das `\\n` zwischen den Ersetzungen kann jede der beiden Falten
    sein), deshalb ist der Fall kein Festfall von T3, der ihn verwürfe (B1)."""
    w = ('8"+000000000', "~00000000000")
    x = kommentar._serialisieren({"patch": '8\\"+000000000\n+M\n+DAwMDAwMDAwMD'})
    for b in w:
        if _in_lesart(_normteile_ab_8((b,)), x):
            assert _gesperrt(x, (b,)), (x, b)
    aus, ersetzt = geheimnisse._schwaerzen(x, w, False)
    assert aus == schwaerzen(x, bekannt=w)
    assert not _in_lesart(_normteile_ab_8(w), aus), aus
    roh = _sucher(_rohmenge(w))
    assert not any(roh(sicht) for sicht in (aus, aus.replace(MASKE, "-"))), aus
    assert schwaerzen_und_pruefen(x, bekannt=w) == aus
    orakel = _orakelspannen(x, w)
    rand = x.index("+M")
    assert any(a == rand for a, _ in orakel), orakel
    assert all(any(v <= a and e <= b for v, b, _ in ersetzt) for a, e in orakel), (orakel, ersetzt)
    assert _ganz_ersetzt(x, aus, orakel) == "mehrdeutig"


def test_e31_rand_pw_vorn_bleibt() -> None:
    """A1698, Review 2: Ein Faltenpräfix mit Einrückung dahinter liegt vorn nie am Wert (Lesart
    „Daten“: der Leerraum trennt), Präfix und Einrückung der Diff-Zeile bleiben stehen."""
    w = ('8"+000000000', "~00000000000")
    assert schwaerzen("zz0\n+    MDAwMDAwMDAwMD\n+zz", bekannt=w) == f"zz0\n+    {GESCHWAERZT}\n+zz"


def test_e31_rand_nur_passende_zeichen() -> None:
    """A1698, Review 3: Die Erweiterung liest die Zeichen, nicht nur ihre Zahl. Trägt ein
    Normteil am Rand `-`, bleibt ein Faltenpräfix `+` stehen, das keine Lesart braucht."""
    aus = schwaerzen("+key=%c3%a4cdefg\n+next line", bekannt=("\u00e4cdefg-xyz",))
    assert aus == f"+key={GESCHWAERZT}\n+next line"
    aus = schwaerzen("zz\n+%c3%a4cdefghij rest", bekannt=("ab-\u00e4cdefghij",))
    assert aus == f"zz\n+{GESCHWAERZT} rest"
    # Review 4: Ein nur skelettgleicher Treffer zieht kein Randzeichen nach sich, das keine
    # Lesart dem Wert zuordnet (Ausgabe wie vor A1698).
    aus = schwaerzen("zz-0\n+>c%c3%a4\n+  +zz", bekannt=("---0c\u00e4 +.+c1-- ",))
    assert aus == f"zz-{GESCHWAERZT}\n+  +zz"
    aus = schwaerzen("zz\n+XDl-Y3gxeGM4OGJ6O", bekannt=("/a \u00e4__a+ ~\\9~cx1xc88bz8",))
    assert aus == f"zz\n+{GESCHWAERZT}"


def test_e31_rand_langer_lauf_linear(monkeypatch: pytest.MonkeyPatch) -> None:
    """A1698, Review 4: Ein langer Lauf aus `-` vor dem Wert (Trennlinien) kostet linear viele
    Schritte, nicht quadratisch (vorher 22 s für 6000 Zeichen)."""
    zaehler = [0]
    echt = geheimnisse._schritt

    def gezaehlt(stellen: set[int], art: str, d: str) -> set[int]:
        zaehler[0] += 1
        return echt(stellen, art, d)

    monkeypatch.setattr(geheimnisse, "_schritt", gezaehlt)
    w = ('8"+000000000', "~00000000000")
    aus = schwaerzen("zz" + "-" * 6000 + "MDAwMDAwMDAwMD", bekannt=w)
    assert aus.endswith(GESCHWAERZT)
    assert zaehler[0] < 200_000, zaehler[0]


def test_e31_orakel_positivkontrolle() -> None:
    """B6, Regel 6: Das Orakel von T3 schlägt bei C2g-1 an, seine Lesarten enthalten die drei
    alten, und die Spannenabdeckung unterscheidet ganz von teilweise ersetzt. Sonst wären die
    Aussagen von T3 leer."""
    assert _in_lesart(_normteile_ab_8((W_C2F,)), _C2G1)
    assert {_lesart(_C2G1, True), _lesart(_C2G1, False), _lesart_c2e(_C2G1)} <= {
        lesart for lesart, _ in _lesarten_h(_C2G1)
    }
    assert _orakelspannen(_C2G1, _C2G1_WERTE)
    x = "ab12345cd"
    assert _ganz_ersetzt(x, f"ab{GESCHWAERZT}cd", [(2, 7)]) == "frei"
    assert _ganz_ersetzt(x, f"ab{GESCHWAERZT}45cd", [(2, 7)]) == "getroffen"
    assert _ganz_ersetzt(x, f"ab{GESCHWAERZT}45cd", [(2, 5)]) == "frei"


def test_e31_orakel_rohzweig() -> None:
    """Dieselbe Spanne einmal nur im Original und einmal nur nach dem Entmaskieren."""
    x = "abcxyz" + MASKE * 2 + "0189"
    for wert in (x, "abcxyz--0189"):
        assert not _in_lesart(_sucher(_norm_teile(wert)), x)
        assert (0, len(x)) in _orakelspannen(x, (wert,))


def test_e31_orakel_normzweig() -> None:
    """B3: Auch der Normzweig von `_orakelspannen` findet, mit Herkunft. `W_C2F` hat in `_C2G1`
    keinen Rohfund: Die Spanne vom zweiten `YWI` bis hinter `ZWZn` kommt nur über die Falten."""
    spannen = _orakelspannen(_C2G1, (W_C2F,))
    assert (_C2G1.rindex("YWI"), _C2G1.rindex("ZWZn") + 4) in spannen


def test_e31_orakel_b2() -> None:
    x = kommentar._serialisieren({"patch": "%c3%a4+++\n+++++++"})  # Träger von F2-B2
    assert (10, 24) in _orakelspannen(x, ("\xe4" + " " * 11,))


def test_e31_ganz_ersetzt_mehrdeutig_ist_nicht_frei() -> None:
    """B1: Der Kern ersetzt `[1,5)` und `[6,9)` und lässt die `5` an Stelle 5 stehen, mitten in
    der Orakelspanne `(1, 6)`. Dieselbe Ausgabe entsteht auch, wenn die `5` von Stelle 7 stehen
    bleibt: Das Urteil darf nicht „frei“ lauten, weil eine der beiden Zuordnungen frei ist."""
    x = "a12345b5xc"
    aus = f"a{GESCHWAERZT}5{GESCHWAERZT}c"
    assert _ganz_ersetzt(x, aus, [(1, 6)]) == "mehrdeutig"
    assert _ganz_ersetzt(x, aus, [(1, 5)]) == "frei"  # die `5` an Stelle 5 liegt außerhalb


@pytest.mark.parametrize("name", sorted(_ZITAT_TEILE))
def test_e31_zitatzeilen_einzeln_frei(name: str) -> None:
    for zeile in _zitat(_ZITAT_TEILE[name]).split("\n"):
        assert not _gesperrt(zeile, (_ZITAT_W,)), zeile


@pytest.mark.parametrize("name", sorted(_ZITAT_TEILE))
def test_e31_zitatzeilen_ohne_falte_am_anfang(name: str) -> None:
    """Der feste Fall zu T3: Der Fall ist nicht leer (der Teil ist ein Normteil und steht in einer
    Lesart), das Netz sperrt, die Senke schwärzt."""
    teil, w = _ZITAT_TEILE[name], (_ZITAT_W,)
    x = _zitat(teil)
    norm = _normteile_ab_8(w)
    assert teil in _norm_teile(_ZITAT_W)
    assert _in_lesart(norm, x)
    assert _gesperrt(x, w)
    aus = schwaerzen(x, bekannt=w)
    assert GESCHWAERZT in aus
    assert not _in_lesart(norm, aus), aus


# Literale aus den Kalt-Reviews (Plan N3, V1), Werte harmlos.
_HEXFALTUNG = {
    "F1": ("x %0BDqSDDlmxiYW y", "Café Ölbad"),
    "F2a": ("x %-Caf%c3%a\n9%20 y", "Café Ölbad"),
    "F2b": ("x %-Caf%C3%a\n9%20 y", "Café Ölbad"),
    "F2-K11a": ("x %0-Bc929Z\\n 509%3f y", "4X7ay Bc929Z509?"),
    "Vorreview": ("x %-aDg-c\nHNnYnp y", "~h8>psgbzb?vom"),
}
_GANZE_FORM = {
    "A-1": ("x a+b\n+c+d%3F y", "a b c d?", True),
    "A-2": ("x a+b+c+d%3\nF y", "a b c d?", True),
    "A-3": ("x a b\n+c+d%3F y", "a b c d?", False),
    "A-4": ("x a-b\n-c-d%3F y", "a-b-c-d?", True),
}


@pytest.mark.parametrize("fall", sorted(_HEXFALTUNG))
def test_e31_hexfaltung(fall: str) -> None:
    """A1166 (vierte Fassung): `A`–`F` gefaltet statt `%XX` klein. Ein `%XX`, das erst durch das
    Streichen eines `+`/`-` entsteht, und eine Lesart mit anderer Kleinschreibung sperren."""
    text, wert = _HEXFALTUNG[fall]
    assert _gesperrt(text, (wert,))


@pytest.mark.parametrize("fall", sorted(_GANZE_FORM))
def test_e31_ganze_form_ohne_schwelle(fall: str) -> None:
    """A1161 (V1, Befund A aus e3): Eine ganze Form läuft im Skelett ohne Längenschwelle, auch
    mit 7 Skelettzeichen (`abcd%3f`). A-3 ist die Gegenprobe: Leerzeichen bricht die Form."""
    text, wert, sperrt = _GANZE_FORM[fall]
    assert _gesperrt(text, (wert,)) is sperrt


_SKELETT_ALLEIN = {
    "C2g-1": (_C2G1, W_C2F, True),
    **{f: (t, w, True) for f, (t, w) in _HEXFALTUNG.items()},
    **{f: (t, w, s) for f, (t, w, s) in _GANZE_FORM.items()},
}


@pytest.mark.parametrize("fall", sorted(_SKELETT_ALLEIN))
def test_e31_skelett_allein(fall: str) -> None:
    """A1168: die Skelettsicht für sich, ohne Roh- und Lesartsichten, die dieselben Literale noch
    fangen. So trennt jeder Mutant des Skeletts (Streichung, Faltung, Fensterlänge, Schwelle)."""
    text, wert, trifft = _SKELETT_ALLEIN[fall]
    menge = geheimnisse._pruefmenge(tuple(sorted(nutzbar((wert,)))), geheimnisse.RAHMENZEILEN)
    assert geheimnisse._skelett_trifft(text.replace(MASKE, "-"), menge) is trifft


# --- E31: kurze Fenster exakt über die Lücken (V-18, W1, Teil 3) ------------------------------

# Literale aus der Messung v18 (Plan W2), das Base64-Literal aus w4.log Z.80/81 (Generator
# b64_fenster, Seed 1824, Index 8). Der Wert trägt zwölf Zeichen aus U+F000–U+FFFF, darum escapt.
_W_A1161 = "a b c d e f g h ?"
_KURZES_FENSTER = {
    "A1161": ("x a+b+c+d\n+e+f+g+h\n+%3f y", _W_A1161, True),
    "fenster-1": ("x 3+d0-b+3+b-\\r\\n+c%\r\n-26+3+2 y", "3 d0-b 3 b-c& 3 2", True),
    "fenster-2": ("x 2b+1f\n-+0+d+3+d%\r\n-3d y", "2b 1f 0 d 3 d=", True),
    "fenster-3": ("x aa+1+d+3+\\n1+b-%\\n+3a0b y", "aa 1 d 3 1 b-:0b", True),
    "fenster-4": ("x 21+Y+b\\n-+c+a+%\\n3d0 y", "21 Y b c a =0", True),
    "fenster-5": ("x de-d+eX-c+\\ne+f%\n-2f+Yb y", "de-d eX-c e f/ Yb", True),
    "fenster-6": ("x b\n+0-Zb-Y+Z+%\\r\\n+3f2+Z y", "b 0-Zb-Y Z ?2 Z", True),
    "base64": (
        "x -pnO-\r\nbt--Kt--hv y",
        "\uf46d\ufc9e\uf9a2\ufc04\uf08d\uf856\ufb4e\ufaa0\ufa5c\uf6f7\uf2b7\uf87d",
        True,
    ),
    "G1": ("x a-b-c-d\n-e-f-g-h\n-%3f y", _W_A1161, False),  # Striche statt Plus
    "G2": ("x a+b+c+d\n+ e+f+g+h\n+%3f y", _W_A1161, False),  # Präfix mit Leerraum innen
    "G3": ("x a+b+c+d\n+e+f++g+h\n+%3f y", _W_A1161, False),  # ein `+` zu viel
}


@pytest.mark.parametrize("fall", sorted(_KURZES_FENSTER))
def test_e31_kurzes_fenster_luecken(fall: str) -> None:
    """A1161 (dritte Fassung, W1): Ein Fenster mit weniger als `BEKANNT_MIN` Skelettzeichen sperrt,
    wenn eine Lesart es trägt, sonst nicht. G1–G3 tragen es in keiner Lesart (Strich statt Plus,
    Leerraum innen, ein `+` zu viel)."""
    text, wert, sperrt = _KURZES_FENSTER[fall]
    assert _gesperrt(text, (wert,)) is sperrt


def test_e31_h2_gekippte_schreibung_sperrt() -> None:
    """H2 (A1169): Das Skelett faltet `A`–`F`, ein kurzes Base64-Fenster mit gekippter Schreibung
    von a–f sperrt also weiter, obwohl keine Lesart es trägt. Das ist die benannte Abweichung nach
    oben (W1): mehr Sperren, keine Freigabe. Gemessen: 562 von 1000 (Generator b64_fenster)."""
    text, wert, _ = _KURZES_FENSTER["base64"]
    gekippt = text.replace("bt", "Bt")
    assert gekippt != text
    assert _gesperrt(gekippt, (wert,))


# --- E31: Kopfsicht (V-18, V4/V5, Teil 4a) ---------------------------------------------------


def _kopf_orakel(text: str, muster: re.Pattern[str]) -> bool:
    """Eigenes Orakel, nicht der Kern: jede Falte (Umbruch hinter einem Base64-Zeichen, Präfix `+`
    oder `-`, Leerraum, dann ein Base64-Zeichen) in allen 2^m Lesarten (Präfix weg oder bleibt samt
    Leerraum). Steht hinter dem Präfix kein gültiges Zeichen, ist es eine Falte ohne Präfix, und die
    Maske gilt wie in `_lesart`. `muster` steht in mindestens einer Lesart."""

    def weiter(k: int) -> int | None:
        while text[k : k + 1] and text[k] in " \t>":
            k += 1
        ok = text[k : k + 1] and (text[k] in _B64 or text[k] == "=" or text.startswith("\\/", k))
        return k if ok else None

    falten, i = [], 0
    while i < len(text):
        u = next((u for u in _UMBRUECHE if text.startswith(u, i)), None)
        maske = i >= 2 and text[i - 2] == "\\" and text[i - 1].isascii() and text[i - 1].isalnum()
        if u and i and text[i - 1] in _B64 and not maske:
            j = i + len(u)
            p = j if text[j : j + 1] in ("+", "-") else None
            k = weiter(j + 1) if p is not None else None
            if k is None:
                p, k = None, weiter(j)
            if k is not None:
                falten.append((i, p, k))
                i = k
                continue
        i += 1
    mit = [f for f in falten if f[1] is not None]
    for weg in itertools.product((False, True), repeat=len(mit)):
        aus, pos = [], 0
        for f in falten:
            aus.append(text[pos : f[0]])
            if f[1] is not None and not weg[mit.index(f)]:
                aus.append(text[f[1] : f[2]])
            pos = f[2]
        if muster.search("".join(aus + [text[pos:]]).replace("\\/", "/")):
            return True
    return False


_KOPF_FAELLE = {  # Muster -> (Marken, Literale mit Soll); `echt` ist `_PEM_BLOCK`, ungepatcht
    "echt": (4, []),  # nur die Markenzahl, ohne Literale: so braucht der Test keinen Schlüsselkopf
    "kopf": (
        2,
        [("-----BEGIN TESTSCH\nLUESSEL-----", True), ("----BEGIN TESTSCH\nLUESSEL-----", False)],
    ),
    "block": (
        4,
        [
            ("-----BEGIN TESTSCH\nLUESSEL-----\nzeile-eins\n-----END TESTSCHLUESSEL-----", True),
            ("---\n--BEGIN TESTSCHLUESSEL-----", True),
            ("--+---BEGIN TESTSCHLUESSEL-----", False),
            ("----\n-\nBEGIN TESTSCHLUESSEL-----", True),
        ],
    ),
}
_KOPF_MUSTER = {
    "kopf": re.compile(re.escape(KOPF)),
    "block": re.compile(rf"{re.escape(KOPF)}.*?(?:{re.escape(ENDE)}|\Z)", re.DOTALL),
}


@pytest.mark.parametrize("name", sorted(_KOPF_FAELLE))
def test_e31_kopfmuster_abgeleitet(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """V4: Das Kopfmuster wird zur Laufzeit aus `_PEM_BLOCK` abgeleitet (echtes Muster, Kopf mit 3
    Teilen, Block mit 5), trägt an jedem Strichlauf eine Marke, und der Kopftreffer stimmt mit dem
    eigenen 2^m-Orakel überein. Eine andere Teilzahl ist ein `ValueError`."""
    if name in _KOPF_MUSTER:
        monkeypatch.setattr(geheimnisse, "_PEM_BLOCK", _KOPF_MUSTER[name])
    marken, faelle = _KOPF_FAELLE[name]
    abgeleitet = geheimnisse._kopfmuster(geheimnisse._PEM_BLOCK)
    zeichen = (geheimnisse._KOPF_F, geheimnisse._KOPF_B)
    assert sum(abgeleitet.pattern.count(z) for z in zeichen) == marken
    for text, soll in faelle:
        gesehen = geheimnisse._kopf_trifft(geheimnisse._skelett(text))
        assert gesehen is _kopf_orakel(text, geheimnisse._PEM_BLOCK) is soll, text
    with pytest.raises(ValueError):
        geheimnisse._kopfmuster(re.compile("a-----b-----c-----d"))


_KOPF_SPERRT = (  # V5: harmloser Prüfkörper, Muster `kopf`
    "-----BEGIN TESTSCH\nLUESSEL-----\nzeile-eins\n-----END TESTSCHLUESSEL-----",
    "-----BEGIN TESTSCH\\nLUESSEL-----",
    "---\n--BEGIN TESTSCHLUESSEL-----",
    MASKE + "----BEGIN TESTSCH\nLUESSEL-----",
    "%-----BEGIN TESTSCH\nLUESSEL-----",
    "%A-----BEGIN TESTSCH\nLUESSEL-----",
    "x%-----BEGIN TESTSCH\nLUESSEL-----\nzeile-eins",
    "--\n+---BEGIN TESTSCHLUESSEL-----",
    "-----BEGIN TESTSCH\n-LUESSEL-----",
    "-----BEGIN TESTSCHLUESSEL---\r\n-> --\\n- \nzeile-eins",  # trennt K5
    "-----BEGIN TESTSCHLUESSEL----\n- zeile",  # trennt K6
    "-----BEGIN TESTSCHLUESSEL----\n-\tzeile",  # trennt K6
)
_KOPF_FREI = (
    "--+---BEGIN TESTSCHLUESSEL-----",
    "-----BEGIN TESTSCH-LUESSEL-----",
    "----BEGIN TESTSCH\nLUESSEL-----",
    "-----BEGIN TESTSCH\nLUESSEL----",
)


def _kopf_allein(text: str) -> bool:
    """Nur die Kopfsicht auf dem entmaskierten Text: so trennen K3, K5 und K6, obwohl die alten
    Lesarten dieselben Literale noch sperren."""
    return geheimnisse._kopf_trifft(geheimnisse._skelett(text.replace(MASKE, "-")))


@pytest.mark.parametrize("text", _KOPF_SPERRT)
def test_e31_gefalteter_schluesselkopf(text: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(geheimnisse, "_PEM_BLOCK", _KOPF_MUSTER["kopf"])
    assert _kopf_allein(text), text
    assert _gesperrt(text, ()), text


@pytest.mark.parametrize("text", _KOPF_FREI)
def test_e31_gefalteter_kopf_gegenfaelle(text: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(geheimnisse, "_PEM_BLOCK", _KOPF_MUSTER["kopf"])
    assert not _kopf_allein(text), text
    assert not _gesperrt(text, ()), text


def test_e31_kopf_nur_in_gemischter_lesart(monkeypatch: pytest.MonkeyPatch) -> None:
    """Befund 2 (t4a): Der Kopf steht nur in einer gemischten Lesart, die Einbindung in
    `_skelett_trifft` (K-E) allein sperrt ihn."""
    monkeypatch.setattr(geheimnisse, "_PEM_BLOCK", _KOPF_MUSTER["kopf"])
    text = "---\n--BEGIN TESTSCH\n-LUESSEL-----"
    assert _kopf_allein(text)
    assert _gesperrt(text, ())


_KOPF_PROSA = (  # BEGIN … PRIVATE KEY ohne Strichanker, echtes Muster (K4)
    "Die Datei beginnt mit BEGIN RSA PRIVATE KEY und endet mit END RSA PRIVATE KEY.",
    "openssl schreibt seit 1.0 BEGIN PRIVATE KEY statt BEGIN RSA PRIVATE KEY in die Datei",
    "# erkennt BEGIN OPENSSH PRIVATE KEY in hochgeladenen Dateien und meldet sie",
    "grep -l 'BEGIN EC PRIVATE KEY' -r .",
    "--- BEGIN PRIVATE KEY --- (Platzhalter in der Doku)",
    "+ Kopfzeile: BEGIN PGP PRIVATE KEY BLOCK",
    "Ein Schlüssel im Format BEGIN … PRIVATE KEY",
    "begin private key (klein)",
    "BEGIN PRIVATE KEY ohne Striche",
    "-- BEGIN PRIVATE KEY --",
    "---- BEGIN PRIVATE KEY -----",
)
_KOPF_TRENNT = (  # Muster `kopf`, Soll von `_kopf_allein` (Review t4a, Befund 2)
    ("-----BEGIN TEST-SCHLUESSEL-----", False),  # X-Marke (K-X)
    ("--\n- --BEGIN TESTSCHLUESSEL-----", False),  # P-w zählt hinten nie (K-Pi)
    ("-----BEGIN TESTSCHLUESSEL----\n- x", True),  # P-w zählt vorn als 5. Strich (K-Pn)
    ("x\n- ----BEGIN TESTSCHLUESSEL-----", False),  # P-w zählt hinten auch als 5. nicht (M5)
    ("-----BEGIN TESTSCHLUESSEL\n- ----x", False),  # P-w zählt vorn nur als 5. (M6)
)


@pytest.mark.parametrize("text", _KOPF_PROSA)
def test_e31_kopf_ohne_strichanker_bleibt_frei(text: str) -> None:
    assert not _kopf_allein(text), text
    assert not _gesperrt(text, ()), text


@pytest.mark.parametrize(("text", "soll"), _KOPF_TRENNT)
def test_e31_kopf_trennende_faelle(text: str, soll: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(geheimnisse, "_PEM_BLOCK", _KOPF_MUSTER["kopf"])
    assert _kopf_allein(text) is soll, text


def test_e31_gefalteter_kopf_in_der_senke(monkeypatch: pytest.MonkeyPatch) -> None:
    """F5: Die Senke schwärzt einen Schlüsselblock, dessen Kopf eine Falte trägt, ganz. Der Block
    steht roh nicht im Text, nur das Skelett-Kopfmuster findet ihn."""
    monkeypatch.setattr(geheimnisse, "_PEM_BLOCK", _KOPF_MUSTER["block"])
    text = "vor\n-----BEGIN TESTSCH\nLUESSEL-----\nzeile-eins\n-----END TESTSCHLUESSEL-----\nnach"
    aus = schwaerzen(text)
    assert not [s for s in ("TESTSCH", "LUESSEL", "zeile-eins") if s in aus], aus
    assert aus.startswith("vor") and aus.endswith("nach"), aus


def test_b1_maskierter_schluesselblock_in_der_senke(monkeypatch: pytest.MonkeyPatch) -> None:
    """B1 (A1164, dritte Fassung): Die Senke sucht Schlüsselblock, Skelett und Kopf auch auf der
    entmaskierten Sicht. Ein schon serialisierter Block, auch mit gefaltetem Kopf, wird ganz
    geschwärzt, die Umbrüche davor und dahinter bleiben stehen."""
    monkeypatch.setattr(geheimnisse, "_PEM_BLOCK", _KOPF_MUSTER["block"])
    for patch in (
        f"vor\n{SCHLUESSEL_TEXT}\nnach",
        "vor\n-----BEGIN TESTSCH\nLUESSEL-----\nzeile-eins\n-----END TESTSCHLUESSEL-----\nnach",
    ):
        x = kommentar._serialisieren({"patch": patch})
        assert MASKE in x, x
        assert schwaerzen(x) == f'{{"patch":"vor\\n{GESCHWAERZT}\\nnach"}}', x


# --- V-22: Musterspannen auf dem Rohtext (Teil 3c) ---------------------------------------------

# Codex Teil 3, Befund 1, und Messung V-22: Die bekannte Spanne verschluckte den Anker der
# Zuweisungsregel (`secret` in `?-secret`), solange die Muster erst nach ihrem Ersatz liefen.
# Fall 5 trägt keine bekannte Spanne und ist die Positivkontrolle. Fall 2 (`Schlüssel: Wert` ohne
# Anführungszeichen) gehört nicht hierher (T-016, Spec 08 Abschnitt 3).
_V22 = {
    "1": '%3f-sECrEt = "Wiesenblumen"',
    "3": '%3f-secret = "Wiesenblumen"',
    "4": '?-secret = "Wiesenblumen"',
    "5": 'token = "Wiesenblumen"',
}


@pytest.mark.parametrize("fall", sorted(_V22))
def test_v22_muster_auf_dem_rohtext(fall: str) -> None:
    text, bekannt = _V22[fall], ("?-secret",)
    assert "Wiesenblumen" not in schwaerzen(text, bekannt=bekannt)
    assert "Wiesenblumen" not in schwaerzen(text, bekannt=bekannt, zeilentreu=True)
    assert "Wiesenblumen" not in schwaerzen_und_pruefen(text, bekannt=bekannt)


# Plan-Review Teil 3c, Befund 1: Liefen die Muster NUR auf dem Rohtext, ginge verloren, was sie
# bisher über `[geschwärzt]` hinweg fanden (die Adresse über den Ersatz im Kennwort). E31: Funde
# kommen nur hinzu. Je Fall die Stücke, die bdf146f schwärzt.
_V22_ALT = {
    "W1": ('x://localhost+token:"Wiesen/blumen12"@host', ("Wiesen/blumen12",), ("x://", "@")),
    "W3": ('secret = "VVVVWiesen a://localhost:bcdefg"@', ("Wiesen a",), ("secret", "VVVV")),
}


@pytest.mark.parametrize("fall", sorted(_V22_ALT))
def test_v22_bisherige_funde_bleiben(fall: str) -> None:
    text, bekannt, weg = _V22_ALT[fall]
    aus = schwaerzen(text, bekannt=bekannt)
    assert not [s for s in weg if s in aus], aus
