# SPDX-License-Identifier: EUPL-1.2
"""Adressen der Aufgabenseite und der Laufseite (09 §4 „Aufgabe“, W5a)."""

from django.urls import path

from schwabencode_web.aufgaben import (
    ansichten,
    befunde,
    chatstrom,
    fehler_melden,
    handlungsansichten,
    schrittansichten,
    steuerung,
)

A = "p/<str:kurz>/a/<int:aufgabe_id>/"

urlpatterns = [
    path(A, ansichten.aufgabe, name="aufgabe"),
    path(f"{A}chat/strom", chatstrom.chat_strom, name="chat_strom"),
    path(f"{A}lauf/<int:nummer>/", ansichten.lauf, name="lauf"),
]

# Handformulare der Schritte (09 §4 „Handformular“, W5b-1).
urlpatterns += [
    path(f"{A}schritt/<str:kennung>/hand/", schrittansichten.schritt_hand, name="schritt_hand"),
]

# Schreibende Seiten (09 §4 „Annahme“, „Entscheidungen“, „Freigabe“, „Chat“), W5b-2.
urlpatterns += [
    path(f"{A}lauf/<int:nummer>/annahme/", handlungsansichten.annahme, name="annahme"),
    path(
        f"{A}lauf/<int:nummer>/annahme/zurueckweisen/",
        handlungsansichten.annahme_zurueckweisen,
        name="annahme_zurueckweisen",
    ),
    path(f"{A}schritt/entscheidungen/", handlungsansichten.entscheidungen, name="entscheidungen"),
    path(
        f"{A}schritt/plan-freigabe/",
        handlungsansichten.freigabe,
        {"kennung": "plan-freigabe"},
        name="plan_freigabe",
    ),
    path(
        f"{A}schritt/f-freigabe/",
        handlungsansichten.freigabe,
        {"kennung": "f-freigabe"},
        name="f_freigabe",
    ),
    path(f"{A}chat/", handlungsansichten.chat, name="chat"),
    path(
        f"{A}schritt/ueberspringen/",
        handlungsansichten.ueberspringen,
        name="ueberspringen",
    ),
    path(
        f"{A}schritt/deploy-integration/",
        handlungsansichten.deploy,
        {"kennung": "deploy-integration"},
        name="deploy_integration",
    ),
    path(
        f"{A}schritt/deploy-live/",
        handlungsansichten.deploy,
        {"kennung": "deploy-live"},
        name="deploy_live",
    ),
]

# Befunde und Fehler melden (09 §4), W5d.
urlpatterns += [
    path(f"{A}befunde/", befunde.befunde, name="befunde"),
    path("p/<str:kurz>/fehler/", fehler_melden.fehler_melden, name="fehler_melden"),
    path(f"{A}steuern/<str:wahl>/", steuerung.steuern, name="steuern"),
]
