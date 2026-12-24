"""Tabelle 08 Abschnitt 3: je Regel mindestens zwei Treffer und zwei Nicht-Treffer.

Die Beispiele stehen offen im Test, damit der Commit-Riegel sie sieht. Aus Teilen zusammengesetzt
wird nie (Eigentümer 08.12., Freigabe 14.12.2026), entgegen 08 Abschnitt 3 letzter Absatz. Zeilen
in Geheimnisform, die am 14.12.2026 offen geschrieben wurden, tragen eine Freigabemarke; ältere
Zeilen tragen keine. Die Hosts der Webhook-Regel lässt die Architekturregel
„keine Infrastruktur“ nur in dieser Datei zu (`regeln.WEBHOOK_HOSTS`, Leitstand 14.12.2026).
"""

import json
import re
from urllib.parse import quote, quote_plus

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from schwabencode_kern.pruefungen import geheimnisse
from schwabencode_kern.pruefungen.geheimnisse import GESCHWAERZT, finden, schwaerzen
from tests.hilfen.kuerzstellen import SCHLUESSEL_TEXT

# (Regel, Text, ist_treffer)
FAELLE: list[tuple[str, str, bool]] = [
    ("privater_schluessel", "-----BEGIN RSA PRIVATE KEY-----", True),
    ("privater_schluessel", "-----BEGIN PRIVATE KEY-----", True),
    ("privater_schluessel", "-----BEGIN PUBLIC KEY-----", False),
    (
        "privater_schluessel",
        "-----BEGIN PGP PRIVATE KEY BLOCK-----",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    ("privater_schluessel", "-----BEGIN PGP PUBLIC KEY BLOCK-----", False),
    ("privater_schluessel", "BEGIN PRIVATE KEY ohne Striche", False),
    (
        "aws_zugang",
        "key=AKIAABCDEFGHIJKLMNOP",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        True,
    ),
    (
        "aws_zugang",
        "AKIA0123456789ABCDEF Ende",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        True,
    ),
    (
        "aws_zugang",
        "AKIAABCDEFGHIJKLMNO",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        False,
    ),
    (
        "aws_zugang",
        "AKIAABCDEFGHIJKLMNOPQ",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        False,
    ),
    (
        "github_token",
        "ghp_aB3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hJ6",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "github_token",
        "github_pat_AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "github_token",
        "ghp_aB3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hJ",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    (
        "github_token",
        "ghx_aB3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hJ6",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    (
        "gitlab_token",
        "glpat-abcdefghij0123456789",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "gitlab_token",
        "x glpat-abcdefghij0123456789_-ab",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "gitlab_token",
        "glpat-abcdefghij012345678",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        False,
    ),
    (
        "gitlab_token",
        "glpatx-abcdefghij0123456789",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    (
        "slack_token",
        "xoxb-1234567890-abc",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        True,
    ),
    (
        "slack_token",
        "xoxp-abcdefghij",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        True,
    ),
    (
        "slack_token",
        "xoxb-123",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        False,
    ),
    (
        "slack_token",
        "xoxz-1234567890",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        False,
    ),
    (
        "google_api",
        "AIzaSyA1B2C3D4E5F6G7H8I9J0K1L2M3N4O5P6Q",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "google_api",
        "k=AIzaa-a-a-a-a-a-a-a-a-a-a-a-a-a-a-a-a-b",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "google_api",
        "AIzashort",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        False,
    ),
    (
        "google_api",
        "AIzbSyA1B2C3D4E5F6G7H8I9J0K1L2M3N4O5P6Q",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    (
        "anthropic_openai",
        "sk-ant-abcdefghij0123456789",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "anthropic_openai",
        "sk-proj-abcdefghij0123456789",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "anthropic_openai",
        "sk-svcacct-abcdefghij0123456789",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "anthropic_openai",
        "sk-ant-kurz",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        False,
    ),
    (
        "anthropic_openai",
        "sk-andere-abcdefghij0123456789",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    (
        "jwt",
        "eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0.abcdefghijk",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "jwt",
        "t: eyJ0123456789.eyJ0123456789.0123456789",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "jwt",
        "eyJhbGciOiJIUzI1.zdWIiOiIxMjM0",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    ("jwt", "abc.def.ghi", False),
    (
        "paketregister",
        "npm_aB3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hJ6",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "paketregister",
        "pypi-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "paketregister",
        "npm_aB3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hJ",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    (
        "paketregister",
        "pypi-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    (
        "webhook_adresse",
        "https://hooks.slack.com/services/T000/B000/abc123",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "webhook_adresse",
        "https://discordapp.com/api/webhooks/123456/abc_DEF-9",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "webhook_adresse",
        "https://discord.com/api/webhooks/123456/abc",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "webhook_adresse",
        "https://hooks.slack.com/",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        False,
    ),
    (
        "webhook_adresse",
        "https://discord.com/channels/1/2",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    (
        "forgejo_token",
        "Authorization: token 0123456789abcdef0123456789abcdef01234567",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "forgejo_token",
        "TOKEN=0123456789abcdef0123456789abcdef01234567",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "forgejo_token",
        "commit 0123456789abcdef0123456789abcdef01234567",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    (
        "forgejo_token",
        "token 0123456789abcdef0123456789abcdef0123456",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    (
        "zuweisung",
        'password = "s3cr3t-Wert-9876"',  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "zuweisung",
        "api_key: 'abcdefghijkl'",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        True,
    ),
    (
        "zuweisung",
        'secret="abcdefghijkl"',  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        True,
    ),
    ("zuweisung", 'password = "kurz"', False),
    (
        "zuweisung",
        'password = "mein-beispiel-wert"',  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    (
        "zuweisung",
        'token = "changeme-changeme"',  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    (
        "zuweisung",
        'token = "${TOKEN_AUS_UMGEBUNG}"',  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    (
        "zuweisung",
        'api_key = "<hier-eintragen>"',  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
    (
        "adresse_mit_zugang",
        "postgres://konto:geheim99@db/name",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "adresse_mit_zugang",
        "https://u:passwort1@h.example.org",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        True,
    ),
    (
        "adresse_mit_zugang",
        "postgres://konto@db/name",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        False,
    ),
    (
        "adresse_mit_zugang",
        "https://u:kurz@h.example.org",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        False,
    ),
]


@pytest.mark.parametrize(("regel", "text", "treffer"), FAELLE)
def test_regel_treffer_und_nichttreffer(regel: str, text: str, treffer: bool) -> None:
    namen = {t.regel for t in finden(text)}
    assert (regel in namen) is treffer, (regel, namen)


def test_jede_regel_hat_zwei_treffer_und_zwei_nichttreffer() -> None:
    regeln = {r for r, _, _ in FAELLE}
    assert len(regeln) == 13
    for regel in regeln:
        assert sum(1 for r, _, t in FAELLE if r == regel and t) >= 2, regel
        assert sum(1 for r, _, t in FAELLE if r == regel and not t) >= 2, regel


def test_treffer_traegt_zeile_und_nie_den_wert() -> None:
    text = "ok\nzeile mit AKIAABCDEFGHIJKLMNOP drin\nende"  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
    (t,) = finden(text)
    assert (t.zeile, t.regel, t.datei) == (2, "aws_zugang", "")
    assert t.text == f"zeile mit {GESCHWAERZT} drin"
    assert "AKIA" not in t.text


def test_ueberlappende_treffer_ergeben_eine_fundstelle() -> None:
    text = 'token = "ghp_aB3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hJ6"'  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
    assert len(finden(text)) == 1
    assert schwaerzen(text) == GESCHWAERZT


def test_schwaerzen_ersetzt_jeden_treffer() -> None:
    text = "a AKIAABCDEFGHIJKLMNOP b\nc npm_aB3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hJ6 d"  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
    assert schwaerzen(text) == f"a {GESCHWAERZT} b\nc {GESCHWAERZT} d"


def test_text_ohne_treffer_bleibt_gleich() -> None:
    text = "def f(x):\r\n    return x  # nichts\n\n"
    assert schwaerzen(text) == text
    assert finden(text) == []


def test_lange_zeile_ohne_adresse_ist_schnell() -> None:
    assert finden("a" * 200_000) == []


_TEIL = st.sampled_from(
    [
        "AKIAABCDEFGHIJKLMNOP",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        "ghp_aB3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hJ6",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        "token = 'abcdefghijkl'",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
        "Authorization 0123456789abcdef0123456789abcdef01234567",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        "postgres://konto:geheim99@db/x",  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        "-----BEGIN PRIVATE KEY-----",
        "\n",
        " ",
        "abc",
        "xxx",
    ]
)


@given(st.lists(st.one_of(_TEIL, st.text(max_size=20)), max_size=12).map("".join))
@example("")
@example(
    "AKIAABCDEFGHIJKLMNOPpostgres://konto:geheim99@db/x"  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
)  # Treffer wird erst nach dem Schwärzen sichtbar
def test_schwaerzen_entfernt_alle_treffer_und_ist_idempotent(text: str) -> None:
    geschwaerzt = schwaerzen(text)
    assert finden(geschwaerzt) == []
    assert schwaerzen(geschwaerzt) == geschwaerzt


@given(st.text(max_size=200))
def test_text_ohne_treffer_wird_nicht_veraendert(text: str) -> None:
    if not finden(text):
        assert schwaerzen(text) == text


def test_finden_traegt_nach_dem_schwaerzen_kein_geheimnis_mehr() -> None:
    # Die Adresse deckt die Wortgrenze hinter dem Schlüssel; erst der zweite Durchgang sieht ihn.
    text = "AKIAABCDEFGHIJKLMNOPpostgres://konto:geheim99@db/x"  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
    gefunden = finden(text)
    assert gefunden
    assert all("AKIA" not in t.text for t in gefunden)
    assert all(t.text == schwaerzen(text) for t in gefunden)


def test_schwaerzen_ersetzt_den_ganzen_pem_block() -> None:
    text = (
        "vor\n"
        "x = -----BEGIN RSA PRIVATE KEY-----\n"
        "MIIEpAIBAAKCAQEAdummydummydummy\n"
        "VTLw7onLdummydummydummydummy==\n"
        "-----END RSA PRIVATE KEY-----\n"
        "nach"
    )
    assert schwaerzen(text) == f"vor\nx = {GESCHWAERZT}\nnach"


@pytest.mark.parametrize("bekannt", [(), ("PRIVATE KEY",)])
def test_schwaerzen_ersetzt_den_ganzen_pgp_block(bekannt: tuple[str, ...]) -> None:
    """Der PGP-Kopf endet auf „BLOCK-----“; vorher erkannte `_PEM_BLOCK` ihn nicht (Runde 5).
    Ein bekannter Wert im Kopf zerstört den Kopf nicht, bevor der Block erkannt ist (K9b C1)."""
    text = (
        "vor\n"
        "-----BEGIN PGP PRIVATE KEY BLOCK-----\n"  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
        "\n"
        "harmloser Rumpf ohne Schlüssel\n"
        "-----END PGP PRIVATE KEY BLOCK-----\n"
        "nach"
    )
    assert schwaerzen(text, bekannt=bekannt) == f"vor\n{GESCHWAERZT}\nnach"


@pytest.mark.parametrize("bekannt", [(), ("TESTSCHLUESSEL",), ("zeile-eins",)])
def test_schwaerzen_bekannter_wert_im_kopf_laesst_keinen_rumpf(
    bekannt: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex R2E 1 (A840, A1160): Ein bekannter Wert im Kopf eines Schlüsselblocks lässt vom
    Block keinen Rest. Mit der alten Reihenfolge (erst die bekannten Werte, dann `_PEM_BLOCK`)
    zerstört sein Ersatz den Kopf, und Rumpf und Endzeile bleiben. Der harmlose Prüfkörper
    `SCHLUESSEL_TEXT` steht für einen Block, das Muster dazu wie in
    `test_c2g_schluesselblock_mit_umbruch`. `()` und der Wert im Rumpf sind die Gegenproben:
    Sie sind auch mit der alten Reihenfolge grün."""
    kopf, *_, ende = SCHLUESSEL_TEXT.split("\n")
    block = re.compile(rf"{re.escape(kopf)}.*?(?:{re.escape(ende)}|\Z)", re.DOTALL)
    monkeypatch.setattr(geheimnisse, "_PEM_BLOCK", block)
    text = f"vor\n{SCHLUESSEL_TEXT}\nnach"
    assert schwaerzen(text, bekannt=bekannt) == f"vor\n{GESCHWAERZT}\nnach"


def test_schwaerzen_ersetzt_pem_ohne_endzeile_bis_zum_textende() -> None:
    text = "vor\n-----BEGIN PRIVATE KEY-----\nMIIEpAIBAAKCAQEAdummydummydummy\nrest"
    assert schwaerzen(text) == f"vor\n{GESCHWAERZT}"


# --- bekannte Geheimwerte in ihren Kodierungen (K8c 0a, A703) -----------------------------------

# Erfundener Wert ohne Herstellervorsilbe (A302), mit allen Zeichen, an denen sich die Formen
# unterscheiden: `/`, `+`, Leerzeichen, Umlaut, Anführungszeichen, `~`, `\` und ein Steuerzeichen.
SONDERWERT = 'zq7/Rt+2 Lm9ä"Xw4~Kp8\\Vn3\tHb6Jd1'


def _formen_aus_der_vorgabe(w: str) -> set[str]:
    """Die Liste der Vorgabe, unabhängig vom Kern erzeugt (der Test darf urllib benutzen)."""
    basis = [
        w,
        json.dumps(w)[1:-1],
        json.dumps(w, ensure_ascii=False)[1:-1],
        quote(w, safe=""),
        quote(w),
        quote_plus(w),
    ]
    return {*basis, *(b.replace("/", "\\/") for b in basis)}


@pytest.mark.parametrize("form", sorted(_formen_aus_der_vorgabe(SONDERWERT)))
def test_bekannter_wert_wird_in_jeder_form_ganz_geschwaerzt(form: str) -> None:
    """Befund 3 (K8b-Review): wörtlich, JSON mit und ohne ensure_ascii, `\\/`, quote und
    quote_plus. Kein Rest einer Form bleibt stehen (längste zuerst)."""
    assert schwaerzen(f"vor {form} nach", bekannt=(SONDERWERT,)) == f"vor {GESCHWAERZT} nach"


def test_laengste_form_zuerst_ueber_alle_werte() -> None:
    """Steckt ein kürzerer Wert in einem längeren, bleibt vom längeren kein Rest."""
    kurz, lang = "Qm4Wx8Zp2Kd7", "Qm4Wx8Zp2Kd7Rv5Ty9Bn3"
    text = f"a {lang} b {kurz} c"
    erwartet = f"a {GESCHWAERZT} b {GESCHWAERZT} c"
    assert schwaerzen(text, bekannt=(kurz, lang)) == erwartet


@pytest.mark.parametrize(
    ("text", "bekannt"),
    [
        ("Qm4Wx8Zp2Kd7", ("Qm4Wx8", "x8Zp2Kd7")),  # zwei Werte überlappen teilweise
        ("abcabcabc", ("abcabc",)),  # ein Wert überlappt sich selbst
    ],
)
def test_ueberlappende_fundstellen_lassen_keinen_rest(text: str, bekannt: tuple[str, ...]) -> None:
    """Kalt-Review (a), Befund 3: Fundstellen werden zu Spannen zusammengelegt."""
    assert schwaerzen(text, bekannt=bekannt) == GESCHWAERZT


def test_bekannt_vor_den_mustern() -> None:
    """Liefen die Muster zuerst, zerstörten sie den bekannten Wert, und `Zt9Lk4` bliebe stehen."""
    wert = 'Zt9Lk4 api_key = "Qw8Er5Ty2Ui9Op4As7"'
    assert schwaerzen(f"<{wert}>", bekannt=(wert,)) == f"<{GESCHWAERZT}>"


def test_nackter_str_als_bekannt_wird_abgewiesen() -> None:
    """Kalt-Review (a), Befund 4: Ein str ist auch ein Iterable und würde Zeichen für Zeichen
    geschwärzt."""
    with pytest.raises(TypeError, match="kein einzelner str"):
        schwaerzen("Hallo Welt", bekannt="lo")


def test_leerer_bekannter_wert_aendert_nichts() -> None:
    assert schwaerzen("a b c", bekannt=("",)) == "a b c"


def test_bekannt_und_muster_zusammen() -> None:
    text = f'x {SONDERWERT} y\nz api_key = "Qw8Er5Ty2Ui9Op4As7"'
    assert schwaerzen(text, bekannt=(SONDERWERT,)) == f"x {GESCHWAERZT} y\nz {GESCHWAERZT}"


@pytest.mark.parametrize("davor", ["1", "-", ".", "+", "x1", "2.", " "])
def test_adresse_mit_zugang_hinter_ziffer_oder_zeichen(davor: str) -> None:
    """08 §3 `adresse_mit_zugang` ohne Anker: auch hinter einer Ziffer, `-`, `.` oder `+` fällt
    das Kennwort weg. Der Wert entsteht zur Laufzeit, im Quelltext steht keiner."""
    kennwort = "w" * 8
    zeile = f"{davor}https://u:{kennwort}@h.example.org/x"
    assert kennwort not in schwaerzen(zeile)
    assert [t.regel for t in finden(zeile)] == ["adresse_mit_zugang"]
