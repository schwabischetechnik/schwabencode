from buecherei import mahndienst


def test_token_kommt_aus_der_umgebung(monkeypatch):
    monkeypatch.setenv("MAHNDIENST_TOKEN", "aus-der-umgebung")
    assert mahndienst.zugangsdaten()["token"] == "aus-der-umgebung"
