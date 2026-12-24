"""Gateway, Schein-KI und Schritt-Ausführer (docs/spec/06 §1 bis §3, 05 §4 und §5)."""

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import pytest

from schwabencode_kern import ausfuehrer, llm
from schwabencode_kern.ausfuehrer import (
    AusgabeUngueltig,
    Modellprofil,
    ScheinEinstellung,
    Verbindung,
    ZeitlimitErreicht,
    ausfuehren,
    gateway_fuer,
    zusammenfuehren,
)
from schwabencode_kern.definition import (
    Budget,
    Definition,
    Frage,
    LaufGrenzen,
    Modell,
    PaketQuelle,
)
from schwabencode_kern.llm import (
    AnbieterFehler,
    Antwort,
    HttpGateway,
    Nachricht,
    ScheinGateway,
)
from schwabencode_kern.paket import Rohdaten
from schwabencode_kern.paket import schaetzen as paket_schaetzen
from schwabencode_kern.pruefungen.geheimnisse import GESCHWAERZT
from tests.hilfen.kuerzstellen import HARMLOS
from tests.hilfen.uhr import FestUhr, SammelMelder

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["urteil", "punkte"],
    "properties": {
        "urteil": {"type": "string"},
        "punkte": {"type": "array", "items": {"type": "string"}},
    },
}
GUT = {"urteil": "ok", "punkte": ["a"]}
NACHRICHTEN = [Nachricht("system", "System"), Nachricht("user", "Nutzer")]


# ----------------------------------------------------------------------------- Gateway (HTTP)


def _gateway(
    handler: Callable[[httpx.Request], httpx.Response],
    uhr: FestUhr | None = None,
    **kw: Any,
) -> HttpGateway:
    return HttpGateway(
        "http://ki.example.org/v1/",
        uhr or FestUhr(),
        transport=httpx.MockTransport(handler),
        **kw,
    )


def _ok(text: str = "{}", **extra: Any) -> httpx.Response:
    wahl = {"message": {"content": text}, "finish_reason": extra.pop("grund", "stop")}
    return httpx.Response(200, json={"choices": [wahl], **extra})


def _anfragen(g: llm.Gateway, nachrichten: list[Nachricht] | None = None) -> Antwort:
    return g.anfragen(
        nachrichten or NACHRICHTEN,
        SCHEMA,
        modell="m",
        temperatur=0.2,
        max_ausgabe_token=99,
        zeitlimit_s=30,
    )


def test_gateway_json_schema_modus() -> None:
    gesehen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        gesehen.append(r)
        return _ok("{}", usage={"prompt_tokens": 7, "completion_tokens": 3})

    antwort = _anfragen(_gateway(handler, api_schluessel="geheim"))
    r = gesehen[0]
    koerper = json.loads(r.content)
    assert str(r.url) == "http://ki.example.org/v1/chat/completions"
    assert r.headers["Authorization"] == "Bearer geheim"
    assert koerper["model"] == "m" and koerper["temperature"] == 0.2
    assert koerper["max_tokens"] == 99 and koerper["stream"] is False
    assert koerper["messages"] == [
        {"role": "system", "content": "System"},
        {"role": "user", "content": "Nutzer"},
    ]
    assert koerper["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "ausgabe", "strict": True, "schema": SCHEMA},
    }
    assert (antwort.text, antwort.token_eingabe, antwort.token_ausgabe) == ("{}", 7, 3)
    assert antwort.abbruchgrund is None


def test_gateway_json_object_modus_haengt_schema_an_die_systemnachricht() -> None:
    gesehen: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        gesehen.append(json.loads(r.content))
        return _ok()

    _anfragen(_gateway(handler, schema_modus="json_object"))
    k = gesehen[0]
    assert k["response_format"] == {"type": "json_object"}
    assert k["messages"][0]["content"].startswith("System\n\n")
    assert '"urteil"' in k["messages"][0]["content"]
    assert k["messages"][1]["content"] == "Nutzer"


def test_gateway_modus_keiner_ohne_response_format_und_ohne_systemnachricht() -> None:
    gesehen: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        gesehen.append(json.loads(r.content))
        return _ok()

    _anfragen(_gateway(handler, schema_modus="keiner"), [Nachricht("user", "Nur Nutzer")])
    k = gesehen[0]
    assert "response_format" not in k
    assert [m["role"] for m in k["messages"]] == ["system", "user"]
    assert '"punkte"' in k["messages"][0]["content"]


def test_gateway_ohne_schluessel_keine_kopfzeile_und_tokens_werden_geschaetzt() -> None:
    gesehen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        gesehen.append(r)
        return _ok("x" * 30)

    antwort = _anfragen(_gateway(handler, zeichen_je_token=3.0))
    assert "Authorization" not in gesehen[0].headers
    assert antwort.token_eingabe == 4  # 12 Zeichen ÷ 3
    assert antwort.token_ausgabe == 10


def test_gateway_meldet_abbruch_wegen_laenge() -> None:
    antwort = _anfragen(_gateway(lambda r: _ok("{", grund="length")))
    assert antwort.abbruchgrund == "laenge"


def test_gateway_dauer_aus_der_uhr() -> None:
    uhr = FestUhr()

    def handler(r: httpx.Request) -> httpx.Response:
        uhr.vor(1.5)
        return _ok()

    assert _anfragen(_gateway(handler, uhr)).dauer_ms == 1500


def test_gateway_wiederholt_bei_5xx_und_429_mit_den_abstaenden() -> None:
    uhr = FestUhr()
    status = iter([503, 429, 500])

    def handler(r: httpx.Request) -> httpx.Response:
        s = next(status, 200)
        return httpx.Response(s, text="nein") if s != 200 else _ok("fertig")

    assert _anfragen(_gateway(handler, uhr)).text == "fertig"
    assert uhr.geschlafen == [5.0, 20.0, 60.0]


def test_gateway_gibt_nach_drei_wiederholungen_auf() -> None:
    uhr = FestUhr()
    aufrufe: list[int] = []

    def handler(r: httpx.Request) -> httpx.Response:
        aufrufe.append(1)
        return httpx.Response(502, text="schlecht")

    with pytest.raises(AnbieterFehler, match="Status 502"):
        _anfragen(_gateway(handler, uhr))
    assert len(aufrufe) == 4 and uhr.geschlafen == [5.0, 20.0, 60.0]


def test_gateway_wiederholt_bei_netzfehler_und_zeitlimit() -> None:
    uhr = FestUhr()
    folge: list[Exception] = [httpx.ConnectError("weg"), httpx.ReadTimeout("langsam")]

    def handler(r: httpx.Request) -> httpx.Response:
        if folge:
            raise folge.pop(0)
        return _ok("da")

    assert _anfragen(_gateway(handler, uhr)).text == "da"
    assert uhr.geschlafen == [5.0, 20.0]


def test_gateway_netzfehler_dauerhaft() -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("weg")

    with pytest.raises(AnbieterFehler, match="Netzfehler: ConnectError"):
        _anfragen(_gateway(handler))


def test_gateway_4xx_sofort_mit_gekuerztem_antworttext() -> None:
    uhr = FestUhr()
    aufrufe: list[int] = []

    def handler(r: httpx.Request) -> httpx.Response:
        aufrufe.append(1)
        return httpx.Response(400, text="e" * 5000)

    with pytest.raises(AnbieterFehler) as fehler:
        _anfragen(_gateway(handler, uhr))
    assert len(aufrufe) == 1 and uhr.geschlafen == []
    assert str(fehler.value) == "Status 400: " + "e" * 2000


# Testwert ohne Herstellervorsilbe (A302); er liegt über der Grenze von 2000 Zeichen.
_SCHLUESSEL = "zq7Rt2Lm9Xw4Kp8Vn3Hb6Jd1Fs5Gc0Ya"


@pytest.mark.parametrize(
    ("antwort", "vorne"),
    [
        (httpx.Response(401, text="e" * 1990 + _SCHLUESSEL + " danach"), "Status 401: "),
        (
            httpx.Response(200, text="e" * 1990 + _SCHLUESSEL + " danach"),
            "Antwort des Anbieters unlesbar: ",
        ),
    ],
)
def test_gateway_schwaerzt_den_schluessel_vor_dem_kuerzen(
    antwort: httpx.Response, vorne: str
) -> None:
    """Erst schwärzen, dann kürzen (A299): Kein Präfix des Schlüssels überlebt die Grenze."""
    with pytest.raises(AnbieterFehler) as fehler:
        _anfragen(_gateway(lambda r: antwort, api_schluessel=_SCHLUESSEL))
    meldung = str(fehler.value)
    assert _SCHLUESSEL[:10] not in meldung
    assert meldung == vorne + "e" * 1990 + GESCHWAERZT[:10]


# Testwert für die Musterregel `zuweisung`, ohne Herstellervorsilbe (A302).
_MUSTERWERT = "Qw8Er5Ty2Ui9Op4As7Df1Gh"


def test_gateway_schwaerzt_muster_vor_dem_kuerzen() -> None:
    """Befund 5 (K8b-Review): Ohne eigenen Schlüssel greift die Musterregel. Ohne `schwaerzen`
    oder mit Kürzen zuerst bliebe `api_key = "Qw8E…` an der Grenze stehen."""
    text = "e" * 1984 + f' api_key = "{_MUSTERWERT}" danach'
    with pytest.raises(AnbieterFehler) as fehler:
        _anfragen(_gateway(lambda r: httpx.Response(401, text=text)))
    meldung = str(fehler.value)
    assert _MUSTERWERT[:6] not in meldung
    assert meldung == "Status 401: " + "e" * 1984 + " " + GESCHWAERZT + " da"


_SONDERSCHLUESSEL = "zq7/Rt2+Lm9Xw4Kp8Vn3Hb6Jd1Fs5"


@pytest.mark.parametrize(
    "form",
    [_SONDERSCHLUESSEL.replace("/", "\\/"), quote(_SONDERSCHLUESSEL, safe="")],
)
def test_gateway_schwaerzt_den_kodierten_schluessel(form: str) -> None:
    """Befund 3 (K8b-Review): Der eigene Schlüssel JSON-escaped oder URL-kodiert."""
    antwort = httpx.Response(401, text=f'{{"echo": "{form}"}}')
    with pytest.raises(AnbieterFehler) as fehler:
        _anfragen(_gateway(lambda r: antwort, api_schluessel=_SONDERSCHLUESSEL))
    assert str(fehler.value) == f'Status 401: {{"echo": "{GESCHWAERZT}"}}'


@pytest.mark.parametrize(
    "antwort",
    [
        httpx.Response(200, text="kein json"),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": None}}]}),
        httpx.Response(200, json=["liste"]),
    ],
)
def test_gateway_unlesbare_antwort_ist_anbieterfehler(antwort: httpx.Response) -> None:
    with pytest.raises(AnbieterFehler, match="unlesbar|ohne Text"):
        _anfragen(_gateway(lambda r: antwort))


# ----------------------------------------------------------------------------- Schein-KI


def _schein(ordner: Path, uhr: FestUhr | None = None, **kw: Any) -> ScheinGateway:
    return ScheinGateway(ordner, uhr or FestUhr(), **kw)


def _lege(ordner: Path, name: str, inhalt: Any) -> None:
    ordner.mkdir(parents=True, exist_ok=True)
    (ordner / name).write_text(json.dumps(inhalt), encoding="utf-8")


def _name(g: llm.Gateway, name: str) -> str:
    return g.anfragen(
        NACHRICHTEN,
        SCHEMA,
        modell="m",
        temperatur=0,
        max_ausgabe_token=1,
        zeitlimit_s=60,
        name=name,
    ).text


def test_schein_dateiwahl_nimmt_die_erste_vorhandene(tmp_path: Path) -> None:
    for datei in ("x.json", "x.f.json", "x.f.r2.json"):
        _lege(tmp_path, datei, datei)
    assert _name(_schein(tmp_path, fall="f", runde=2), "x") == '"x.f.r2.json"'
    assert _name(_schein(tmp_path, fall="f", runde=1), "x") == '"x.f.json"'
    assert _name(_schein(tmp_path, fall="g", runde=2), "x") == '"x.json"'
    assert _schein(tmp_path).ist_schein


def test_schein_ohne_datei_ist_ein_fehler(tmp_path: Path) -> None:
    with pytest.raises(AnbieterFehler, match="Keine Schein-Antwort 'y'"):
        _name(_schein(tmp_path), "y")


def test_schein_antwort_traegt_geschaetzte_tokens(tmp_path: Path) -> None:
    _lege(tmp_path, "antwort.json", GUT)
    a = _schein(tmp_path, zeichen_je_token=2.0).anfragen(
        NACHRICHTEN, SCHEMA, modell="m", temperatur=0, max_ausgabe_token=1, zeitlimit_s=1
    )
    assert a.token_eingabe == 6 and a.token_ausgabe > 0 and a.abbruchgrund is None


def test_schein_fall_haengt_wartet_bis_zum_zeitlimit(tmp_path: Path) -> None:
    uhr = FestUhr()
    vorher = uhr.jetzt()
    with pytest.raises(AnbieterFehler, match="Zeitlimit"):
        _name(_schein(tmp_path, uhr, fall="haengt"), "antwort")
    assert uhr.geschlafen == [60] and (uhr.jetzt() - vorher).total_seconds() == 60


def test_schein_fall_ungueltig_erst_kaputt_dann_gueltig(tmp_path: Path) -> None:
    _lege(tmp_path, "antwort.json", GUT)
    g = _schein(tmp_path, fall="ungueltig")
    assert _name(g, "antwort") == "Das ist kein gültiges JSON."
    assert json.loads(_name(g, "antwort")) == GUT
    assert json.loads(_name(g, "antwort")) == GUT  # und bleibt gültig


def test_schein_folge_der_reihe_nach_dann_fertig(tmp_path: Path) -> None:
    runde = {
        "ueberlegung": "lesen",
        "werkzeug": "lesen",
        "argumente": dict.fromkeys(llm._KEINE_ARGUMENTE),
    }
    _lege(tmp_path, "folge.json", [runde, runde])
    g = _schein(tmp_path)
    assert json.loads(_name(g, "folge"))["werkzeug"] == "lesen"
    assert json.loads(_name(g, "folge"))["werkzeug"] == "lesen"
    letzte = json.loads(_name(g, "folge"))
    assert letzte["werkzeug"] == "fertig" and letzte["argumente"]["zusammenfassung"] == "fertig"
    assert json.loads(_name(g, "folge"))["werkzeug"] == "fertig"  # bleibt erschöpft


def test_schein_folge_muss_eine_liste_sein(tmp_path: Path) -> None:
    _lege(tmp_path, "folge.json", {"nein": 1})
    with pytest.raises(AnbieterFehler, match="keine Liste"):
        _name(_schein(tmp_path), "folge")


def test_schein_folge_je_runde_und_instanz_getrennt(tmp_path: Path) -> None:
    _lege(tmp_path, "folge.json", [{"a": 1}])
    _lege(tmp_path, "folge.standard.r2.json", [{"b": 2}])
    assert json.loads(_name(_schein(tmp_path, runde=1), "folge")) == {"a": 1}
    assert json.loads(_name(_schein(tmp_path, runde=2), "folge")) == {"b": 2}
    assert json.loads(_name(_schein(tmp_path, runde=1), "folge")) == {"a": 1}


# ----------------------------------------------------------------------------- gateway_fuer


def _profil(verbindung: Verbindung | None = None) -> Modellprofil:
    return Modellprofil("pruefer", "modell-x", verbindung=verbindung)


def test_gateway_fuer_ohne_verbindung_ist_die_schein_ki(tmp_path: Path) -> None:
    g = gateway_fuer(_profil(), ScheinEinstellung(tmp_path, "gewollt", 3), uhr=FestUhr())
    assert isinstance(g, ScheinGateway) and g.ist_schein


def test_gateway_fuer_erzwingt_schein_ki_trotz_verbindung(tmp_path: Path) -> None:
    profil = _profil(Verbindung("http://ki.example.org/v1"))
    g = gateway_fuer(profil, ScheinEinstellung(tmp_path), uhr=FestUhr(), schein_erzwingen=True)
    assert isinstance(g, ScheinGateway)


def test_gateway_fuer_mit_verbindung_ist_http() -> None:
    profil = _profil(Verbindung("http://ki.example.org/v1", "k", "keiner"))
    g = gateway_fuer(profil, uhr=FestUhr())
    assert isinstance(g, HttpGateway) and not g.ist_schein


def test_gateway_fuer_schein_ki_braucht_einstellung() -> None:
    with pytest.raises(ValueError, match="ScheinEinstellung"):
        gateway_fuer(_profil(), uhr=FestUhr())


# ----------------------------------------------------------------------------- Ausführer


class Skript:
    """Ein Gateway mit vorgegebenen Antworten, das alle Anfragen aufzeichnet."""

    ist_schein = False

    def __init__(self, uhr: FestUhr, *antworten: str | Antwort, dauer_s: float = 0.0) -> None:
        self.uhr = uhr
        self.antworten = list(antworten)
        self.dauer_s = dauer_s
        self.aufrufe: list[dict[str, Any]] = []

    def anfragen(
        self,
        nachrichten: list[Nachricht],
        schema: dict[str, Any],
        *,
        modell: str,
        temperatur: float,
        max_ausgabe_token: int,
        zeitlimit_s: int,
        name: str = "antwort",
    ) -> Antwort:
        self.aufrufe.append(
            {
                "nachrichten": nachrichten,
                "schema": schema,
                "modell": modell,
                "temperatur": temperatur,
                "max": max_ausgabe_token,
                "zeitlimit": zeitlimit_s,
                "name": name,
            }
        )
        self.uhr.vor(self.dauer_s)
        a = self.antworten.pop(0)
        return a if isinstance(a, Antwort) else Antwort(a, 10, 5, 0)


class Quelle:
    def __init__(self, roh: dict[str, str | Sequence[str]], mehr: Rohdaten | None = None) -> None:
        self.roh = roh
        self.mehr = mehr or {}
        self.gefragt: list[tuple[str, dict[str, Any]]] = []

    def holen(self) -> Rohdaten:
        return self.roh

    def ergaenzen(self, frage: Frage, ausgabe: dict[str, Any]) -> Rohdaten:
        self.gefragt.append((frage.kennung, ausgabe))
        return self.mehr


def _d(**kw: Any) -> Definition:
    grundlage: dict[str, Any] = {
        "kennung": "plan-review",
        "version": 1,
        "titel": "T",
        "ausfuehrer": frozenset({"ki"}),
        "vorgabe_ausfuehrer": "ki",
        "lauf": LaufGrenzen(1800, 1, 2),
        "prompt": "Prüfe {{projektname}} in Runde {{runde}}.",
        "schema": SCHEMA,
        "hash": "sha256:0",
        "quelle": "anwendung",
        "zerlegung": "keine",
        "ueberlauf": "kuerzen",
        "modell": Modell("pruefer", 0.1),
        "budget": Budget(0, 0),
        "paket": (PaketQuelle("plan", pflicht=True),),
    }
    return Definition(**{**grundlage, **kw})


def _lauf(
    d: Definition,
    gw: Skript,
    quelle: Quelle | None = None,
    uhr: FestUhr | None = None,
    melder: SammelMelder | None = None,
    **kw: Any,
) -> ausfuehrer.Laufergebnis:
    return ausfuehren(
        d,
        _profil(),
        quelle or Quelle({"plan": "PLAN"}),
        gw,
        uhr or gw.uhr,
        melder or SammelMelder(),
        **kw,
    )


def test_einfacher_lauf_baut_zwei_nachrichten_und_liefert_das_ergebnis() -> None:
    uhr = FestUhr()
    gw = Skript(uhr, json.dumps(GUT), dauer_s=2)
    e = _lauf(_d(), gw, rahmen="RAHMEN", projektname="Demo", runde=3)
    a = gw.aufrufe[0]
    assert [n.rolle for n in a["nachrichten"]] == ["system", "user"]
    assert a["nachrichten"][0].inhalt == "RAHMEN\n\nPrüfe Demo in Runde 3."
    assert a["nachrichten"][1].inhalt == "## plan\n\nPLAN"
    assert (a["modell"], a["temperatur"], a["max"], a["name"]) == (
        "modell-x",
        0.1,
        4000,
        "antwort",
    )
    assert e.ausgabe == GUT and e.modell == "modell-x" and not e.gekuerzt
    assert (e.token_eingabe, e.token_ausgabe, e.dauer_ms) == (10, 5, 2000)
    assert e.rohausgaben == (json.dumps(GUT),) and len(e.eingabe) == 1
    assert e.eingabe[0].quellen[0].text == "PLAN"


def test_ausgabebudget_der_definition_geht_vor_dem_des_profils() -> None:
    gw = Skript(FestUhr(), json.dumps(GUT))
    _lauf(_d(budget=Budget(0, 123)), gw)
    assert gw.aufrufe[0]["max"] == 123


def test_ohne_rahmen_und_modell_bleibt_der_prompt_allein() -> None:
    gw = Skript(FestUhr(), json.dumps(GUT))
    _lauf(_d(prompt="Nur Prompt", modell=None), gw)
    assert gw.aufrufe[0]["nachrichten"][0].inhalt == "Nur Prompt"
    assert gw.aufrufe[0]["temperatur"] == 0.0


def test_umzaeunte_antwort_wird_gelesen() -> None:
    gw = Skript(FestUhr(), "```json\n" + json.dumps(GUT) + "\n```")
    assert _lauf(_d(), gw).ausgabe == GUT


def test_schein_ki_markiert_den_lauf(tmp_path: Path) -> None:
    _lege(tmp_path, "antwort.json", GUT)  # 06 §2: ohne Frage und Ebene heißt die Datei antwort
    uhr = FestUhr()
    g = gateway_fuer(_profil(), ScheinEinstellung(tmp_path), uhr=uhr)
    e = ausfuehren(_d(), _profil(), Quelle({"plan": "P"}), g, uhr, SammelMelder())
    assert e.modell == "schein" and e.ausgabe == GUT


def test_reparatur_haengt_die_fehlerliste_an() -> None:
    gw = Skript(FestUhr(), '{"urteil": 1}', json.dumps(GUT))
    e = _lauf(_d(), gw)
    assert e.ausgabe == GUT and len(e.rohausgaben) == 2
    zweite = gw.aufrufe[1]["nachrichten"]
    assert [n.rolle for n in zweite] == ["system", "user", "assistant", "user"]
    assert zweite[2].inhalt == '{"urteil": 1}'
    assert zweite[3].inhalt.startswith("Deine Antwort war ungültig: ")
    assert zweite[3].inhalt.endswith(". Antworte erneut, vollständig, nur mit dem JSON-Objekt.")
    assert "/urteil" in zweite[3].inhalt
    assert len(gw.aufrufe[0]["nachrichten"]) == 2  # die erste Anfrage bleibt unverändert


def test_kein_json_ist_ein_reparaturfall() -> None:
    gw = Skript(FestUhr(), "Hallo, hier ist meine Antwort", json.dumps(GUT))
    assert _lauf(_d(), gw).ausgabe == GUT
    assert "kein gültiges JSON" in gw.aufrufe[1]["nachrichten"][-1].inhalt


def test_abbruch_nach_den_reparaturversuchen() -> None:
    gw = Skript(FestUhr(), "x", "y", "z", json.dumps(GUT))
    with pytest.raises(AusgabeUngueltig, match="Ausgabe ungültig nach 3 Versuchen"):
        _lauf(_d(), gw)
    assert len(gw.aufrufe) == 3


def test_ohne_reparaturversuche_genau_eine_anfrage() -> None:
    gw = Skript(FestUhr(), "x", json.dumps(GUT))
    with pytest.raises(AusgabeUngueltig, match="nach 1 Versuchen"):
        _lauf(_d(lauf=LaufGrenzen(1800, 0, 0)), gw)
    assert len(gw.aufrufe) == 1


def test_antwort_zu_lang_wird_wie_ungueltig_behandelt() -> None:
    gw = Skript(FestUhr(), Antwort('{"urteil": "o', 10, 5, 0, "laenge"), json.dumps(GUT))
    assert _lauf(_d(), gw).ausgabe == GUT
    assert "Antwort zu lang, fasse dich kürzer" in gw.aufrufe[1]["nachrichten"][-1].inhalt


def test_programmregel_loest_reparatur_aus() -> None:
    fragen: list[str | None] = []

    def regel(ausgabe: dict[str, Any], frage: str | None, quellen: Rohdaten) -> list[str]:
        fragen.append(frage)
        assert dict(quellen) == {"plan": "PLAN"}  # die Start-Rohdaten, auch ohne Zerlegung
        return [] if ausgabe["urteil"] == "ok" else ["urteil muss ok sein"]

    gw = Skript(FestUhr(), json.dumps({"urteil": "schlecht", "punkte": []}), json.dumps(GUT))
    assert _lauf(_d(), gw, programmregeln=regel).ausgabe == GUT
    assert "urteil muss ok sein" in gw.aufrufe[1]["nachrichten"][-1].inhalt
    assert fragen == [None, None]  # ohne Zerlegung je Frage keine Fragekennung (A232)


def test_zeitlimit_vor_der_anfrage() -> None:
    uhr = FestUhr()
    gw = Skript(uhr, json.dumps(GUT))
    uhr.vor(0)
    d = _d(lauf=LaufGrenzen(9, 1, 2))
    with pytest.raises(ZeitlimitErreicht):
        _lauf(d, gw)
    assert gw.aufrufe == []


def test_zeitlimit_wird_an_das_gateway_als_restzeit_gereicht() -> None:
    uhr = FestUhr()
    gw = Skript(uhr, "x", json.dumps(GUT), dauer_s=100)
    _lauf(_d(lauf=LaufGrenzen(1800, 1, 2)), gw)
    assert [a["zeitlimit"] for a in gw.aufrufe] == [1800, 1700]


def test_zeitlimit_zwischen_zwei_versuchen() -> None:
    uhr = FestUhr()
    gw = Skript(uhr, "x", json.dumps(GUT), dauer_s=95)
    with pytest.raises(ZeitlimitErreicht) as fehler:
        _lauf(_d(lauf=LaufGrenzen(100, 1, 2)), gw)
    assert len(gw.aufrufe) == 1
    # Kernplan A4p-3 (1): die bis dahin geholten Rohantworten reisen mit (02 Z.182).
    assert fehler.value.rohausgaben == ("x",)


def test_zeitlimit_ohne_anfrage_traegt_keine_rohantwort() -> None:
    gw = Skript(FestUhr(), json.dumps(GUT))
    with pytest.raises(ZeitlimitErreicht) as fehler:
        _lauf(_d(lauf=LaufGrenzen(9, 1, 2)), gw)
    assert fehler.value.rohausgaben == ()


# --- Name der Anfrage für die Schein-KI (06 §2)


def test_schein_name_frage_sonst_ebene_sonst_antwort() -> None:
    frage = Frage("begriffe", "?", (), ())
    assert ausfuehrer.schein_name(frage, "db") == "begriffe"
    assert ausfuehrer.schein_name(None, "db") == "db"
    assert ausfuehrer.schein_name(None, None) == "antwort"


def test_audit_fragt_unter_der_ebene_an_ein_schritt_ohne_frage_unter_antwort(
    tmp_path: Path,
) -> None:
    """Zusatzpunkt K4: früher fragte der Ausführer unter der Schrittkennung (`audit`,
    `f-ursache`) und die Schein-KI fand keine Datei."""
    _lege(tmp_path, "db.json", GUT)
    _lege(tmp_path, "antwort.json", {"urteil": "a", "punkte": []})
    audit = _d(kennung="audit", ebenen={"db": "PUNKTE"})
    g = gateway_fuer(_profil(), ScheinEinstellung(tmp_path), uhr=FestUhr())
    e = ausfuehren(
        audit, _profil(), Quelle({"plan": "P"}), g, FestUhr(), SammelMelder(), ebene="db"
    )
    assert e.ausgabe == GUT
    g2 = gateway_fuer(_profil(), ScheinEinstellung(tmp_path), uhr=FestUhr())
    e2 = ausfuehren(
        _d(kennung="f-ursache"), _profil(), Quelle({"plan": "P"}), g2, FestUhr(), SammelMelder()
    )
    assert e2.ausgabe == {"urteil": "a", "punkte": []}


def test_systemnachricht_samt_rahmen_geht_vom_paketbudget_ab() -> None:
    """Kernplan A4p-1 (1): das Paket bekommt den fertigen Systemtext; der Rahmen zählt mit."""
    d = _d(budget=Budget(100, 0), prompt="p" * 40)
    profil = Modellprofil("p", "m", zeichen_je_token=4.0)
    gw = Skript(FestUhr(), json.dumps(GUT), json.dumps(GUT))
    ohne = ausfuehren(d, profil, Quelle({"plan": "z" * 2000}), gw, gw.uhr, SammelMelder())
    mit = ausfuehren(
        d, profil, Quelle({"plan": "z" * 2000}), gw, gw.uhr, SammelMelder(), rahmen="r" * 160
    )
    system = gw.aufrufe[1]["nachrichten"][0].inhalt
    assert len(ohne.eingabe[0].als_markdown()) <= (100 - 10) * 4
    assert len(mit.eingabe[0].als_markdown()) <= 400 - 4 * paket_schaetzen(system, 4.0)
    assert len(mit.eingabe[0].als_markdown()) < len(ohne.eingabe[0].als_markdown())


# --- Zerlegung je Frage


def _fragen_d(**kw: Any) -> Definition:
    fragen = (
        Frage("erste", "Was ist das Urteil?", (PaketQuelle("plan", pflicht=True),), ("urteil",)),
        Frage("zweite", "Welche Punkte?", (PaketQuelle("antwort:erste"),), ("punkte",)),
    )
    return _d(zerlegung="je_frage", fragen=fragen, **kw)


def test_je_frage_fuehrt_antworten_weiter_und_ergaenzt_rohdaten() -> None:
    uhr = FestUhr()
    gw = Skript(uhr, '{"urteil": "ok"}', '{"punkte": ["p1", "p2"]}')
    quelle = Quelle({"plan": "PLAN"}, {"treffer_suche": "T"})
    melder = SammelMelder()
    e = _lauf(_fragen_d(), gw, quelle, melder=melder)
    assert e.ausgabe == {"urteil": "ok", "punkte": ["p1", "p2"]}
    assert melder.meldungen == ["Frage 1 von 2", "Frage 2 von 2"]
    assert [a["name"] for a in gw.aufrufe] == ["erste", "zweite"]
    assert gw.aufrufe[0]["schema"]["required"] == ["urteil"]
    assert gw.aufrufe[1]["schema"]["required"] == ["punkte"]
    assert gw.aufrufe[0]["nachrichten"][0].inhalt.endswith("Was ist das Urteil?")
    zweite = gw.aufrufe[1]["nachrichten"][1].inhalt
    assert zweite.startswith("## antwort:erste") and '"urteil": "ok"' in zweite
    assert [k for k, _ in quelle.gefragt] == ["erste", "zweite"]
    assert quelle.gefragt[0][1] == {"urteil": "ok"}
    assert len(e.eingabe) == 2 and len(e.rohausgaben) == 2
    assert e.eingabe[0].frage == "erste"


def test_je_frage_spaetere_frage_sieht_ergaenzte_rohdaten() -> None:
    fragen = (
        Frage("a", "A?", (PaketQuelle("plan"),), ("urteil",)),
        Frage("b", "B?", (PaketQuelle("treffer_suche", pflicht=True),), ("punkte",)),
    )
    gw = Skript(FestUhr(), '{"urteil": "u"}', '{"punkte": []}')
    _lauf(
        _d(zerlegung="je_frage", fragen=fragen), gw, Quelle({"plan": "P"}, {"treffer_suche": "TT"})
    )
    assert "TT" in gw.aufrufe[1]["nachrichten"][1].inhalt


def test_je_frage_gesamtausgabe_wird_gegen_das_ganze_schema_geprueft() -> None:
    fragen = (Frage("a", "A?", (PaketQuelle("plan"),), ("urteil",)),)
    gw = Skript(FestUhr(), '{"urteil": "u"}')
    with pytest.raises(AusgabeUngueltig, match="Gesamtausgabe ungültig.*punkte"):
        _lauf(_d(zerlegung="je_frage", fragen=fragen), gw)


def test_je_frage_programmregel_scheitert_schon_an_der_ersten_frage() -> None:
    fragen: list[str | None] = []

    def regel(ausgabe: dict[str, Any], frage: str | None, quellen: Rohdaten) -> list[str]:
        fragen.append(frage)
        return ["immer falsch"]

    gw = Skript(FestUhr(), *['{"urteil": "ok"}'] * 3)
    with pytest.raises(AusgabeUngueltig, match="nach 3 Versuchen"):
        _lauf(_fragen_d(), gw, programmregeln=regel)
    # Der Haken läuft auch bei Fragen mit `felder` (A771): die erste Frage scheitert an ihm in
    # allen drei Versuchen, die Gesamtprüfung wird gar nicht erreicht.
    assert fragen == ["erste"] * 3


def test_regel_nur_an_der_gesamtausgabe() -> None:
    """Scheitert die Regel nur bei der Gesamtprüfung (`frage is None`), kommt die Meldung von
    dort, nachdem der Haken bei beiden Fragen mit `felder` lief."""
    fragen: list[str | None] = []

    def regel(ausgabe: dict[str, Any], frage: str | None, quellen: Rohdaten) -> list[str]:
        fragen.append(frage)
        return ["nur gesamt falsch"] if frage is None else []

    gw = Skript(FestUhr(), '{"urteil": "ok"}', '{"punkte": []}')
    with pytest.raises(AusgabeUngueltig, match="Gesamtausgabe ungültig: nur gesamt falsch"):
        _lauf(_fragen_d(), gw, programmregeln=regel)
    assert fragen == ["erste", "zweite", None]


def test_je_frage_mit_feldern_repariert_ueber_den_haken() -> None:
    """Eine Frage mit `felder` wird über den Haken repariert (A771): die erste Antwort lehnt er ab,
    die zweite gilt; die zweite Anfrage trägt den Fehlertext des Hakens."""
    d = _d(
        zerlegung="je_frage",
        fragen=(Frage("f", "F?", (PaketQuelle("plan", pflicht=True),), ("urteil", "punkte")),),
    )

    def regel(ausgabe: dict[str, Any], frage: str | None, quellen: Rohdaten) -> list[str]:
        return [] if ausgabe["urteil"] == "ok" else ["urteil muss ok sein"]

    gw = Skript(FestUhr(), json.dumps({"urteil": "schlecht", "punkte": []}), json.dumps(GUT))
    assert _lauf(d, gw, programmregeln=regel).ausgabe == GUT
    assert len(gw.aufrufe) == 2
    assert "urteil muss ok sein" in gw.aufrufe[1]["nachrichten"][-1].inhalt


def test_je_frage_programmregel_bekommt_die_fragekennung() -> None:
    """Fragen ohne `felder` prüfen das ganze Schema: der Haken bekommt je Frage ihre Kennung,
    die Gesamtprüfung `None` (Kernplan A4o-4, A232)."""
    fragen: list[str | None] = []

    def regel(ausgabe: dict[str, Any], frage: str | None, quellen: Rohdaten) -> list[str]:
        fragen.append(frage)
        return []

    d = _d(
        zerlegung="je_frage",
        fragen=(
            Frage("erste", "E?", (PaketQuelle("plan", pflicht=True),), ()),
            Frage("zweite", "Z?", (PaketQuelle("plan", pflicht=True),), ()),
        ),
    )
    gw = Skript(FestUhr(), json.dumps(GUT), json.dumps(GUT))
    _lauf(d, gw, programmregeln=regel)
    assert fragen == ["erste", "zweite", None]


def test_haken_bekommt_die_quellen() -> None:
    """Der Haken bekommt als dritte Angabe die Quellen des Laufs: je Frage die bisherigen Antworten
    und die Ergänzung, bei der Gesamtprüfung alle Antworten (A1350)."""
    aufrufe: list[tuple[str | None, dict[str, str | Sequence[str]]]] = []

    def regel(ausgabe: dict[str, Any], frage: str | None, quellen: Rohdaten) -> list[str]:
        aufrufe.append((frage, dict(quellen)))  # Kopie: `roh` wächst im Lauf weiter
        return []

    fragen = (
        Frage("erste", "E?", (PaketQuelle("plan", pflicht=True),), ()),
        Frage("zweite", "Z?", (PaketQuelle("plan", pflicht=True),), ()),
    )
    gw = Skript(FestUhr(), json.dumps(GUT), json.dumps(GUT))
    quelle = Quelle({"plan": "P"}, {"mehr": "M"})
    _lauf(_d(zerlegung="je_frage", fragen=fragen), gw, quelle, programmregeln=regel)
    assert [f for f, _ in aufrufe] == ["erste", "zweite", None]
    zweite, gesamt = aufrufe[1][1], aufrufe[2][1]
    assert "antwort:erste" in zweite and zweite["mehr"] == "M"
    assert "antwort:erste" in gesamt and "antwort:zweite" in gesamt
    assert all(q["plan"] == "P" for _, q in aufrufe)  # die Start-Rohdaten in jedem Aufruf


def test_frage_wird_als_platzhalter_oder_angehaengt() -> None:
    fragen = (Frage("f", "Die Frage", (PaketQuelle("plan"),), ()),)
    gw = Skript(FestUhr(), json.dumps(GUT))
    _lauf(_d(zerlegung="je_frage", fragen=fragen, prompt="Vor {{frage}} nach"), gw)
    assert gw.aufrufe[0]["nachrichten"][0].inhalt == "Vor Die Frage nach"


def test_ebene_pruefpunkte_werden_angehaengt_oder_eingesetzt() -> None:
    d = _d(kennung="audit", ebenen={"db": "PUNKTE"}, prompt="Ebene {{ebene}}.")
    gw = Skript(FestUhr(), json.dumps(GUT), json.dumps(GUT))
    _lauf(d, gw, ebene="db")
    assert gw.aufrufe[0]["nachrichten"][0].inhalt == "Ebene db.\n\nPUNKTE"
    _lauf(_d(ebenen={"db": "PUNKTE"}, prompt="Mit {{pruefpunkte}}!"), gw, ebene="db")
    assert gw.aufrufe[1]["nachrichten"][0].inhalt == "Mit PUNKTE!"


# --- Überlauf teilen


def test_teilen_stellt_je_teil_eine_anfrage_und_fuehrt_die_ausgaben_zusammen() -> None:
    d = _d(
        ueberlauf="teilen",
        prompt="",
        budget=Budget(60, 0),
        paket=(PaketQuelle("plan", pflicht=True), PaketQuelle("dateien")),
    )
    stuecke = [f"datei{i}:" + "x" * 50 for i in range(6)]
    quelle = Quelle({"plan": "P", "dateien": stuecke})
    profil = Modellprofil("pruefer", "m", zeichen_je_token=4.0)
    uhr = FestUhr()
    antworten = [json.dumps({"urteil": f"u{i}", "punkte": [f"p{i}"]}) for i in range(10)]
    gw = Skript(uhr, *antworten)
    e = ausfuehren(d, profil, quelle, gw, uhr, SammelMelder())
    teile = len(e.eingabe)
    assert teile > 1 and len(gw.aufrufe) == teile
    assert e.ausgabe["urteil"] == "u0"  # erstes nichtleeres Textfeld gewinnt
    assert e.ausgabe["punkte"] == [f"p{i}" for i in range(teile)]  # Listen aneinandergehängt


# --- Zusammenführen und Kürzung


def test_zusammenfuehren_listen_anhaengen_text_erster_nichtleerer() -> None:
    a = {"l": ["1"], "t": "", "z": 0, "o": {}}
    b = {"l": ["2"], "t": "zweiter", "z": 5, "o": {"x": 1}}
    c = {"l": [], "t": "dritter", "extra": None}
    assert zusammenfuehren([a, b, c]) == {
        "l": ["1", "2"],
        "t": "zweiter",
        "z": 0,
        "o": {"x": 1},
        "extra": None,
    }


def test_zusammenfuehren_gemischte_typen_nehmen_den_ersten_nichtleeren() -> None:
    assert zusammenfuehren([{"w": None}, {"w": ["a"]}]) == {"w": ["a"]}
    assert zusammenfuehren([{"w": None}, {"w": None}]) == {"w": None}


def test_gekuerztes_paket_wird_gemeldet() -> None:
    gw = Skript(FestUhr(), json.dumps(GUT))
    d = _d(budget=Budget(40, 0), prompt="")
    quelle = Quelle({"plan": "z" * 2000})
    e = ausfuehren(
        d, Modellprofil("p", "m", zeichen_je_token=4.0), quelle, gw, gw.uhr, SammelMelder()
    )
    assert e.gekuerzt


def test_blinde_quelle_im_paket_ist_ein_fehler() -> None:
    from schwabencode_kern.paket import PaketFehler

    d = _d(blind=("autor_urteil",), paket=(PaketQuelle("autor_urteil"),))
    with pytest.raises(PaketFehler, match="autor_urteil"):
        _lauf(d, Skript(FestUhr(), "x"), Quelle({"autor_urteil": "gut"}))


# --- Schwärzen des Pakets (01 §8, A832)


def test_bekannte_werte_gehen_ins_paket_und_der_profilschluessel_dazu() -> None:
    """Der Ausführer gibt `bekannt` an das Paket weiter und nimmt den Schlüssel des eigenen
    Profils dazu; so ist er auch in der Messung dabei. Die Werte sind harmlos."""
    gw = Skript(FestUhr(), json.dumps(GUT))
    profil = Modellprofil(
        "pruefer", "modell-x", verbindung=Verbindung("http://ki.example.org/v1", "profilwert0815")
    )
    e = ausfuehren(
        _d(),
        profil,
        Quelle({"plan": f"a {HARMLOS} b profilwert0815 c"}),
        gw,
        gw.uhr,
        SammelMelder(),
        bekannt=(HARMLOS,),
    )
    gesendet = gw.aufrufe[0]["nachrichten"][1].inhalt
    for text in (gesendet, *(q.text for p in e.eingabe for q in p.quellen)):
        assert HARMLOS not in text and "profilwert0815" not in text


def test_bekannt_als_str_ist_im_ausfuehrer_ein_fehler() -> None:
    gw = Skript(FestUhr(), json.dumps(GUT))
    with pytest.raises(TypeError):
        _lauf(_d(), gw, bekannt=HARMLOS)


def test_temperatur_des_laufs_ersetzt_die_der_definition() -> None:
    """R6 (B6): Arm 2 des Diff-Reviews läuft mit eigener Temperatur."""
    gw = Skript(FestUhr(), json.dumps(GUT))
    _lauf(_d(), gw, temperatur=0.4)
    assert gw.aufrufe[0]["temperatur"] == 0.4
