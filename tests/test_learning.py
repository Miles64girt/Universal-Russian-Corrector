"""Tests for the personal learning system (ТЗ §16, points 1–14).

Everything here runs without Qt, without the worker thread and without Windows
integration: the learning service is an ordinary Python object with an SQLite
file, so the whole feedback loop can be checked deterministically.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from urc.learning import LearningService
from urc.models import Change


@pytest.fixture()
def service(tmp_path):
    service = LearningService(tmp_path / "learning.sqlite3")
    assert service.open()
    yield service
    service.close()


def apply(service, original, corrected, changes=(), token=""):
    return service.note_applied(
        original=original,
        corrected=corrected,
        changes=list(changes),
        scope="field",
        undo_token=token,
    )


def comma_change(position: int = 7) -> Change:
    return Change(
        kind="punctuation", start=position, end=position, original="", replacement=","
    )


def word_change(start: int, end: int, original: str, replacement: str) -> Change:
    return Change(
        kind="spelling", start=start, end=end, original=original, replacement=replacement
    )


# --------------------------------------------------------------- 1. словарь
def test_frequent_unknown_words_become_personal_vocabulary(service):
    """A term used again and again stops being treated as a mistake."""
    for _ in range(6):
        apply(service, "Купи гигачатовый чай", "Купи гигачатовый чай.")
    entry = service.model.word("гигачатовый")
    assert entry is not None
    assert entry.exposures >= 6
    assert not entry.suspect
    assert service.gate.word_strength("гигачатовый") >= 0.45
    assert service.gate.allow_spelling("гигачатовый", "гигачатовская") is False


# ---------------------------------------------------- 2. технические термины
def test_technical_term_is_remembered(service):
    for _ in range(6):
        apply(service, "Поднял постгресовый кластер", "Поднял постгресовый кластер.")
    assert service.gate.word_strength("постгресовый") >= 0.45
    assert not service.gate.allow_spelling("постгресовый", "постгрессовый")


# ------------------------------------------------------------------ 3. имена
def test_proper_name_is_defended_after_two_undos(service):
    change = word_change(0, 5, "Алиса", "Алисия")
    for token in ("a", "b"):
        apply(service, "Алиса пришла", "Алисия пришла", [change], token)
        assert service.note_undo(token) is True
    assert service.gate.allow_spelling("Алиса", "Алисия") is False


# --------------------------------------------------------- 4. одна отмена
def test_one_undo_alone_is_not_a_ban(service):
    change = word_change(0, 5, "Алиса", "Алисия")
    apply(service, "Алиса пришла", "Алисия пришла", [change], "token")
    assert service.note_undo("token") is True
    assert service.gate.allow_spelling("Алиса", "Алисия") is True


def test_confirmed_correction_outweighs_one_undo(service):
    change = word_change(0, 5, "Алиса", "Алисия")
    apply(service, "Алиса пришла", "Алисия пришла", [change], "first")
    service.observe_capture(selection="Алисия пришла", full="Алисия пришла")
    apply(service, "Алиса пришла", "Алисия пришла", [change], "second")
    service.note_undo("second")
    assert service.gate.allow_spelling("Алиса", "Алисия") is True


# ------------------------------------------------ 5. повторяющиеся отмены
def test_repeated_undos_suppress_the_same_replacement(service):
    change = word_change(0, 6, "Вероника", "Веронию")
    for token in ("a", "b"):
        apply(service, "Вероника пришла", "Веронию пришла", [change], token)
        service.note_undo(token)
    # Two explicit undos of the exact same pair are enough to stop it.
    assert service.gate.allow_spelling("Вероника", "Веронию") is False


def test_context_veto_does_not_leak_to_other_contexts(service):
    change = comma_change(7)
    for token in ("a", "b", "c"):
        apply(service, "Я думаю это правильно", "Я думаю, это правильно.", [change], token)
        service.note_undo(token)
    assert service.gate.allow_punctuation("", "думаю", "это") is False
    assert service.gate.allow_punctuation("", "сказал", "что") is True
    assert service.gate.allow_punctuation("", "вижу", "что") is True


# --------------------------------------- 6. повторяющиеся ошибки и правки
def test_manual_variant_becomes_the_answer_after_three_edits(service):
    change = word_change(4, 11, "канфета", "конфетка")
    for _ in range(3):
        apply(service, "Дай канфета", "Дай конфетка", [change])
        learned = service.observe_capture(selection="Дай конфета", full="Дай конфета")
        assert learned >= 1
    assert service.gate.mapping_for("канфета") == "конфета"
    # The rejected suggestion is discounted, and the user's variant now wins
    # the ranking even before it becomes a deterministic mapping.
    pair = service.model.rule("spelling_pair", "канфета→конфетка")
    assert pair is not None and pair.confidence < 0


def test_single_manual_edit_does_not_create_a_rule(service):
    change = word_change(4, 11, "канфета", "конфетка")
    apply(service, "Дай канфета", "Дай конфетка", [change])
    service.observe_capture(selection="Дай конфета", full="Дай конфета")
    assert service.gate.mapping_for("канфета") == ""


def test_user_added_comma_is_learned_as_positive_evidence(service):
    apply(service, "Я думаю это правильно", "Я думаю это правильно.")
    service.observe_capture(selection="Я думаю, это правильно.", full="Я думаю, это правильно.")
    entry = service.model.rule("comma", "after:думаю|before:это")
    assert entry is not None
    assert entry.positive > 0


# ------------------------------------------------ 7. защита от переобучения
def test_lookalike_typo_is_never_defended(service):
    """A word with an obvious one-edit neighbour is a typo, not a term."""
    for _ in range(6):
        apply(service, "Дай канфета", "Дай канфета.")
    entry = service.model.word("канфета")
    assert entry is not None
    assert entry.suspect is True
    assert service.gate.word_strength("канфета") == 0.0


def test_counters_track_acceptance_and_reverts(service):
    change = comma_change(7)
    apply(service, "Я думаю это правильно", "Я думаю, это правильно.", [change], "a")
    service.note_undo("a")
    apply(service, "Я думаю это правильно", "Я думаю, это правильно.", [change], "b")
    service.observe_capture(selection="Я думаю, это правильно.", full="Я думаю, это правильно.")
    stats = service.stats()
    assert stats.reverted == 1
    assert stats.accepted == 1
    assert stats.operations == 2


# ------------------------------------------------ 8. сохранение после старта
def test_learning_survives_restart(tmp_path):
    path = tmp_path / "learning.sqlite3"
    first = LearningService(path)
    assert first.open()
    change = comma_change(7)
    for token in ("a", "b", "c"):
        first.note_applied(
            original="Я думаю это правильно",
            corrected="Я думаю, это правильно.",
            changes=[change],
            scope="field",
            undo_token=token,
        )
        first.note_undo(token)
    first.close()

    second = LearningService(path)
    assert second.open()
    assert second.gate.allow_punctuation("", "думаю", "это") is False
    assert second.stats().rules >= 1
    second.close()


# ------------------------------------------------------------------ 9. сброс
def test_reset_removes_every_learned_decision(service):
    change = comma_change(7)
    for token in ("a", "b", "c"):
        apply(service, "Я думаю это правильно", "Я думаю, это правильно.", [change], token)
        service.note_undo(token)
    assert service.gate.allow_punctuation("", "думаю", "это") is False
    stats = service.reset()
    assert stats.words == 0 and stats.rules == 0
    assert stats.accepted == 0 and stats.reverted == 0
    assert service.gate.allow_punctuation("", "думаю", "это") is True
    assert service.model.stats()["words"] == 0


def test_reset_is_stored_in_the_base(tmp_path):
    path = tmp_path / "learning.sqlite3"
    first = LearningService(path)
    first.open()
    first.note_applied(
        original="Я думаю это правильно",
        corrected="Я думаю, это правильно.",
        changes=[comma_change(7)],
        scope="field",
        undo_token="t",
    )
    first.note_undo("t")
    first.reset()
    first.close()
    second = LearningService(path)
    second.open()
    assert second.gate.allow_punctuation("", "думаю", "это") is True
    second.close()


# ------------------------------------------------------- 10. выключение
def test_disabled_learning_records_nothing(service):
    service.set_enabled(False)
    change = word_change(0, 5, "Алиса", "Алисия")
    apply(service, "Алиса пришла", "Алисия пришла", [change], "token")
    assert service.model.stats()["operations"] == 0
    assert service.gate.allow_spelling("Алиса", "Алисия") is True
    assert service.gate.allow_punctuation("", "думаю", "это") is True


# --------------------------------------------------- 11. приватность/локальность
def test_learning_package_uses_no_network():
    import urc.learning as package

    folder = Path(package.__file__).parent
    forbidden = (
        "http.client",
        "urllib.request",
        "urllib.error",
        "socket",
        "requests",
        "ssl",
        "smtplib",
    )
    for module in folder.glob("*.py"):
        source = module.read_text(encoding="utf-8")
        for token in forbidden:
            assert f"import {token}" not in source, module.name
            assert f"from {token}" not in source, module.name


def test_base_never_stores_the_sentence(tmp_path):
    path = tmp_path / "learning.sqlite3"
    service = LearningService(path)
    service.open()
    phrase = "Секретное предложение про кота"
    service.note_applied(
        original=phrase,
        corrected=phrase + ".",
        changes=[comma_change(9)],
        scope="field",
        undo_token="t",
    )
    service.note_undo("t")
    store = service._store
    assert store is not None
    connection = store._open()
    assert connection is not None
    values: list[str] = []
    for table, columns in (
        ("feedback", ("rule", "src", "dst", "final", "ctx")),
        ("personal_dictionary", ("word", "surface")),
        ("dictionary_context", ("word", "ctx")),
        ("learned_rules", ("key", "preferred")),
    ):
        for row in connection.execute(f"SELECT {', '.join(columns)} FROM {table}"):
            values.extend(str(item or "") for item in row)
    assert values
    assert all(len(item) <= 64 for item in values), "в базе есть фрагмент длиннее 64 символов"
    service.close()
    blob = path.read_bytes()
    assert phrase.encode("utf-8") not in blob
    assert phrase.casefold().encode("utf-8") not in blob


# --------------------------------------------------------- 12. производительность
def test_learning_adds_no_threads(tmp_path):
    before = threading.active_count()
    service = LearningService(tmp_path / "learning.sqlite3")
    service.open()
    apply(service, "Я думаю это правильно", "Я думаю, это правильно.", [comma_change(7)], "t")
    service.note_undo("t")
    service.close()
    assert threading.active_count() == before


def test_decisions_are_cheap(service):
    for index in range(300):
        service.model.note_rule("comma", f"after:слово{index}", negative=1.0)
        service.model.note_word(f"термин{index}", exposure=3)
    started = time.perf_counter()
    for index in range(2000):
        service.gate.allow_punctuation("", f"слово{index % 300}", "это")
        service.gate.allow_spelling(f"термин{index % 300}", "терминчик")
        service.gate.spelling_bonus("слово", "слово2")
    elapsed = time.perf_counter() - started
    assert elapsed < 0.5, f"6000 решений заняли {elapsed:.3f} с"


def test_database_stays_compact(service):
    change = comma_change(7)
    for _ in range(300):
        apply(service, "Я думаю это правильно", "Я думаю, это правильно.", [change], "t")
        service.note_undo("t")
    assert service.stats().db_bytes < 4 * 1024 * 1024
    store = service._store
    assert store is not None
    assert store.counts()["feedback"] <= 2000


@pytest.mark.windows
def test_worker_opens_the_learning_base_at_startup(tmp_path):
    """The existing correction worker owns the base: no extra thread or process."""
    from PySide6.QtWidgets import QApplication

    from urc.worker import CorrectionService

    app = QApplication.instance() or QApplication([])  # noqa: F841
    path = tmp_path / "learning.sqlite3"
    learning = LearningService(path)
    worker = CorrectionService(learning=learning)
    try:
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not learning.ready:
            time.sleep(0.02)
        assert learning.ready is True
        assert path.is_file()
    finally:
        worker.stop()
    assert learning.ready is True
