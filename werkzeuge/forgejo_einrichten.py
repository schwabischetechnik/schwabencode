# SPDX-License-Identifier: EUPL-1.2
"""Richtet das Test-Forgejo aus compose.test.yml ein (docs/spec/12-tests-und-abnahme.md §3).

Läuft im Dienst `entwicklung` (werkzeuge/testumgebung.sh) und spricht nur mit
`SC_TEST_FORGEJO_URL`. Es braucht nur httpx und die Standardbibliothek, nichts aus schwabencode.

Wiederholbar: Ein zweiter Lauf legt nichts an und ändert nichts. Was es schon gibt, wird übernommen;
Passwörter und Tokens kommen dann aus der Testwerte-Datei. Legt an:
- Nutzer anna, bert, lea, fremd, sc-bot (Mail unter example.org, ohne Passwortwechsel);
- Organisation `werkstatt` mit `testprojekt` (Inhalt aus tests/hilfen/testprojekt/, ein Commit auf
  `main` über die Contents-API, also ohne git) und `leer` (nur README, ohne `.schwabencode/`);
- anna im Team Owners von `werkstatt` (Organisations-Etiketten in S01), sonst niemand;
- Mitarbeit: anna admin, bert write, lea read, sc-bot write; fremd bekommt nichts;
- für sc-bot den Kommentar- und den Code-Schlüssel (13 §2), für anna einen Lese-Schlüssel der Tests;
- die OAuth-Anwendung `schwabencode-test` des Admins.

Umgebung: SC_TEST_FORGEJO_URL, SC_TEST_FORGEJO_ADMIN_TOKEN (je Lauf frisch, nie in einer Datei;
gültig bis `testumgebung.sh runter`, A649),
SC_TEST_WERTE (Datei im flüchtigen Volumen `testwerte`). Die Datei bekommt je Lauf einen Eintrag in
`laeufe` mit dem, was angelegt wurde, und den IDs. So belegt der Rauchtest die Wiederholbarkeit
(A691).
"""

import base64
import json
import os
import secrets
import sys
from pathlib import Path
from typing import Any

import httpx

TESTPROJEKT = Path(__file__).resolve().parent.parent / "tests" / "hilfen" / "testprojekt"
ORGANISATION = "werkstatt"
NUTZER = ("anna", "bert", "lea", "fremd", "sc-bot")
MITARBEIT = {"anna": "admin", "bert": "write", "lea": "read", "sc-bot": "write"}
BESITZERIN = "anna"  # einzige im Team Owners von werkstatt (neben dem Admin, der sie anlegt)
REPOS = ("testprojekt", "leer")
# Bereiche nach 13 §2, geprüft gegen Forgejo 15.0.12 (A691).
BOT_TOKENS = {
    "kommentar": ["write:issue", "read:repository", "read:user"],
    "code": ["write:repository", "read:user"],
}
LESER_TOKEN = ["read:issue", "read:repository", "read:user", "read:organization"]
OAUTH_NAME = "schwabencode-test"
# Rückkehradressen: Vorgabe der Tests (tests/hilfen/web_einstellungen.py) und `make vorfuehrung`.
OAUTH_RUECKKEHR = [
    "http://localhost:8000/anmelden/rueckkehr/",
    "http://127.0.0.1:8000/anmelden/rueckkehr/",
]


class Fehler(Exception):
    pass


class Einrichtung:
    def __init__(self, url: str, admin_token: str, werte: dict[str, Any]) -> None:
        self.url = url.rstrip("/")
        self.werte = werte
        self.angelegt: list[str] = []
        self.admin = httpx.Client(
            base_url=f"{self.url}/api/v1",
            headers={"Authorization": f"token {admin_token}"},
            timeout=30,
        )

    # --- Anfragen ------------------------------------------------------------------------------

    @staticmethod
    def _pruefen(antwort: httpx.Response, *erwartet: int) -> httpx.Response:
        if antwort.status_code not in erwartet:
            anfrage = antwort.request
            raise Fehler(
                f"{anfrage.method} {anfrage.url.path}: {antwort.status_code} {antwort.text[:300]}"
            )
        return antwort

    def _als(self, nutzer: str) -> httpx.Client:
        """Basic-Anmeldung eines Nutzers (Tokens anlegen geht nur so)."""
        passwort = self.werte["nutzer"][nutzer]["passwort"]
        return httpx.Client(base_url=f"{self.url}/api/v1", auth=(nutzer, passwort), timeout=30)

    def _token_gilt(self, wert: str, nutzer: str) -> bool:
        antwort = httpx.get(
            f"{self.url}/api/v1/user", headers={"Authorization": f"token {wert}"}, timeout=30
        )
        return antwort.status_code == 200 and antwort.json().get("login") == nutzer

    # --- Schritte ------------------------------------------------------------------------------

    def nutzer(self) -> None:
        alle = self.werte.setdefault("nutzer", {})
        for name in NUTZER:
            bekannt = alle.get(name, {})
            antwort = self.admin.get(f"/users/{name}")
            if antwort.status_code == 404:
                passwort = secrets.token_urlsafe(18)
                daten = {
                    "username": name,
                    "email": f"{name}@example.org",
                    "password": passwort,
                    "must_change_password": False,
                }
                neu = self._pruefen(self.admin.post("/admin/users", json=daten), 201).json()
                alle[name] = {"id": neu["id"], "passwort": passwort}
                self.angelegt.append(f"nutzer:{name}")
                continue
            vorhanden = self._pruefen(antwort, 200).json()
            if not bekannt.get("passwort"):
                # Nutzer da, Passwort verloren (Datei fehlt): neu setzen, sonst kein Token.
                passwort = secrets.token_urlsafe(18)
                daten = {
                    "login_name": name,
                    "source_id": 0,
                    "password": passwort,
                    "must_change_password": False,
                }
                self._pruefen(self.admin.patch(f"/admin/users/{name}", json=daten), 200)
                bekannt = {"passwort": passwort}
                self.angelegt.append(f"passwort:{name}")
            alle[name] = {"id": vorhanden["id"], "passwort": bekannt["passwort"]}

    def organisation(self) -> None:
        if self.admin.get(f"/orgs/{ORGANISATION}").status_code == 404:
            daten = {"username": ORGANISATION, "visibility": "public"}
            self._pruefen(self.admin.post("/orgs", json=daten), 201)
            self.angelegt.append(f"organisation:{ORGANISATION}")

    def besitzerin(self) -> None:
        """anna kommt ins Team „Owners“ der Organisation. Organisations-Etiketten darf nur ein
        Besitzer anlegen (S01, Prüfpunkt W5, Leitstand 13.12.2026). Alle anderen Nutzer bleiben
        ohne Rolle in der Organisation: Tests für Nicht-Besitzer und Nicht-Admins nehmen bert, lea
        oder fremd."""
        teams = self._pruefen(self.admin.get(f"/orgs/{ORGANISATION}/teams"), 200).json()
        owners = [t for t in teams if t.get("name") == "Owners"]
        if len(owners) != 1:
            raise Fehler(f"Team Owners in {ORGANISATION} nicht eindeutig: {len(owners)}")
        pfad = f"/teams/{owners[0]['id']}/members/{BESITZERIN}"
        if self.admin.get(pfad).status_code == 200:
            return
        self._pruefen(self.admin.put(pfad), 204)
        self.angelegt.append(f"besitzerin:{ORGANISATION}:{BESITZERIN}")

    def _testprojekt_dateien(self) -> list[dict[str, str]]:
        dateien = []
        for pfad in sorted(TESTPROJEKT.rglob("*")):
            if not pfad.is_file() or "__pycache__" in pfad.parts:
                continue
            inhalt = base64.b64encode(pfad.read_bytes()).decode("ascii")
            relativ = pfad.relative_to(TESTPROJEKT).as_posix()
            dateien.append({"operation": "create", "path": relativ, "content": inhalt})
        if not dateien:
            raise Fehler(f"{TESTPROJEKT} ist leer")
        return dateien

    def repos(self) -> None:
        alle = self.werte.setdefault("repos", {})
        for name in REPOS:
            pfad = f"/repos/{ORGANISATION}/{name}"
            antwort = self.admin.get(pfad)
            if antwort.status_code == 404:
                daten = {
                    "name": name,
                    "default_branch": "main",
                    "auto_init": name == "leer",
                    "private": True,
                }
                self._pruefen(self.admin.post(f"/orgs/{ORGANISATION}/repos", json=daten), 201)
                self.angelegt.append(f"repo:{name}")
                antwort = self.admin.get(pfad)
            repo = self._pruefen(antwort, 200).json()
            # Auch beim Wiederholen: Scheiterte das Einspielen einmal, ist das Repo noch leer.
            if name == "testprojekt" and repo.get("empty"):
                inhalt = {
                    "branch": "main",
                    "message": "Testprojekt",
                    "files": self._testprojekt_dateien(),
                }
                self._pruefen(self.admin.post(f"{pfad}/contents", json=inhalt), 201)
                self.angelegt.append("inhalt:testprojekt")
            alle[name] = {"id": repo["id"], "voller_name": repo["full_name"]}
            for nutzer, recht in MITARBEIT.items():
                self._mitarbeit(pfad, nutzer, recht)

    def _mitarbeit(self, pfad: str, nutzer: str, recht: str) -> None:
        """Für ein Mitglied des Teams Owners meldet Forgejo `owner` statt des eingetragenen Rechts.
        Bei der Besitzerin zählt darum der Eintrag als Mitarbeiterin (204), nicht das gemeldete
        Recht: So endet jeder Lauf im selben Zustand, und der zweite ändert nichts (A691)."""
        if nutzer == BESITZERIN:
            if self.admin.get(f"{pfad}/collaborators/{nutzer}").status_code == 204:
                return
        else:
            antwort = self.admin.get(f"{pfad}/collaborators/{nutzer}/permission")
            if antwort.status_code == 200 and antwort.json().get("permission") == recht:
                return
        daten = {"permission": recht}
        self._pruefen(self.admin.put(f"{pfad}/collaborators/{nutzer}", json=daten), 204)
        self.angelegt.append(f"mitarbeit:{pfad}:{nutzer}:{recht}")

    def _token(self, nutzer: str, name: str, bereiche: list[str]) -> dict[str, Any]:
        """Ein benanntes Token des Nutzers. Ein gültiges aus der Datei bleibt; sonst werden
        Tokens gleichen Namens gelöscht und eines neu angelegt."""
        bekannt = self.werte.get("tokens", {}).get(name)
        if bekannt and self._token_gilt(bekannt["wert"], nutzer):
            return dict(bekannt)
        with self._als(nutzer) as client:
            liste = self._pruefen(client.get(f"/users/{nutzer}/tokens"), 200).json()
            for alt in liste:
                if alt.get("name") == name:
                    self._pruefen(client.delete(f"/users/{nutzer}/tokens/{alt['id']}"), 204)
            daten = {"name": name, "scopes": bereiche}
            neu = self._pruefen(client.post(f"/users/{nutzer}/tokens", json=daten), 201).json()
        self.angelegt.append(f"token:{nutzer}:{name}")
        return {"id": neu["id"], "wert": neu["sha1"], "nutzer": nutzer, "bereiche": bereiche}

    def tokens(self) -> None:
        tokens = {name: self._token("sc-bot", name, b) for name, b in BOT_TOKENS.items()}
        tokens["leser"] = self._token("anna", "leser", LESER_TOKEN)
        self.werte["tokens"] = tokens

    def oauth(self) -> None:
        bekannt = self.werte.get("oauth") or {}
        liste = self._pruefen(self.admin.get("/user/applications/oauth2"), 200).json()
        vorhanden = [a for a in liste if a.get("name") == OAUTH_NAME]
        passend = [
            a
            for a in vorhanden
            if a.get("client_id") == bekannt.get("client_id")
            and sorted(a.get("redirect_uris") or []) == sorted(OAUTH_RUECKKEHR)
        ]
        if passend and bekannt.get("client_secret"):
            return
        # Das Secret gibt Forgejo nur beim Anlegen heraus: ohne es neu anlegen.
        for alt in vorhanden:
            antwort = self.admin.delete(f"/user/applications/oauth2/{alt['id']}")
            self._pruefen(antwort, 204)
        daten = {
            "name": OAUTH_NAME,
            "confidential_client": True,
            "redirect_uris": OAUTH_RUECKKEHR,
        }
        neu = self._pruefen(self.admin.post("/user/applications/oauth2", json=daten), 201).json()
        self.werte["oauth"] = {
            "id": neu["id"],
            "name": OAUTH_NAME,
            "client_id": neu["client_id"],
            "client_secret": neu["client_secret"],
            "rueckkehr": OAUTH_RUECKKEHR,
        }
        self.angelegt.append(f"oauth:{OAUTH_NAME}")

    def ids(self) -> dict[str, Any]:
        w = self.werte
        return {
            "nutzer": {n: w["nutzer"][n]["id"] for n in NUTZER},
            "repos": {r: w["repos"][r]["id"] for r in REPOS},
            "tokens": {t: w["tokens"][t]["id"] for t in sorted(w["tokens"])},
            "oauth": w["oauth"]["id"],
        }


def lesen(datei: Path) -> dict[str, Any]:
    if not datei.exists():
        return {}
    werte: dict[str, Any] = json.loads(datei.read_text(encoding="utf-8"))
    return werte


def schreiben(datei: Path, werte: dict[str, Any]) -> None:
    """Atomar: erst eine temporäre Datei im selben Ordner, dann `os.replace`."""
    vorlaeufig = datei.with_name(f".{datei.name}.{os.getpid()}")
    vorlaeufig.write_text(json.dumps(werte, indent=2, ensure_ascii=False), encoding="utf-8")
    vorlaeufig.chmod(0o644)
    os.replace(vorlaeufig, datei)


def main() -> int:
    url = os.environ["SC_TEST_FORGEJO_URL"]
    datei = Path(os.environ["SC_TEST_WERTE"])
    werte = lesen(datei)
    if werte.get("url") not in (None, url):
        werte = {}  # Datei eines anderen Forgejo: nichts davon übernehmen
    werte["url"] = url
    e = Einrichtung(url, os.environ["SC_TEST_FORGEJO_ADMIN_TOKEN"], werte)
    try:
        e.nutzer()
        e.organisation()
        e.besitzerin()
        e.repos()
        e.tokens()
        e.oauth()
    except (Fehler, httpx.HTTPError) as fehler:
        print(f"forgejo_einrichten: {fehler}", file=sys.stderr)
        return 1
    werte.setdefault("laeufe", []).append({"angelegt": e.angelegt, "ids": e.ids()})
    schreiben(datei, werte)
    print(f"forgejo_einrichten: {len(e.angelegt)} angelegt oder geändert, Werte in {datei}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
