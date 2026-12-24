# Gemeinsame Testeinstellungen: Hypothesis-Profil nach docs/spec/12 Abschnitt 1
# (200 Beispiele, keine Frist, Datenbank unter .hypothesis).
from hypothesis import settings
from hypothesis.database import DirectoryBasedExampleDatabase

settings.register_profile(
    "ci",
    max_examples=200,
    deadline=None,
    database=DirectoryBasedExampleDatabase(".hypothesis"),
)
settings.load_profile("ci")
