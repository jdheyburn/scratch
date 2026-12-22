"""The walk's choices, driven by a scripted prompt."""

from musictrack.commands import reconcile_walk
from musictrack.commands.reconcile_walk import walk
from musictrack.match import PARTIAL, Match
from musictrack.models import AlbumRef
from musictrack.store import Dismissals

ROW = (
    AlbumRef(source="bandcamp-collection", artist="36", album="Ablyss", ref="77"),
    Match(PARTIAL, None, "album-exact", 21, 57, ("Loop",)),
)


class Answers:
    """Stands in for rich's `Prompt.ask`, answering from a script."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    def ask(self, prompt, **kwargs):
        self.asked.append(prompt)
        return self.answers.pop(0)


def test_k_keeps_the_row(monkeypatch, tmp_path):
    answers = Answers("k")
    monkeypatch.setattr(reconcile_walk, "Prompt", answers)
    kept = []
    dismissals = Dismissals(tmp_path / "db.sqlite")
    walk(dismissals, {}, "partial", [ROW], show_library=True, keep=kept.append)
    assert kept == [ROW[0]]
    assert dismissals.hidden() == {}
    assert "eep what I have" in answers.asked[0]


def test_no_k_without_a_keeper(monkeypatch, tmp_path):
    answers = Answers("k", "s")
    monkeypatch.setattr(reconcile_walk, "Prompt", answers)
    walk(Dismissals(tmp_path / "db.sqlite"), {}, "absent", [ROW], show_library=False)
    assert len(answers.asked) == 2
    assert "eep" not in answers.asked[0]
