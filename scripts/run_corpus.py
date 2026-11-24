"""Run the Russian corpus and print quality metrics (developer tool).

Usage:
    python scripts/run_corpus.py              # local LanguageTool on port 8123
    python scripts/run_corpus.py --no-lt      # built-in rules only
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from corpus_utils import load_corpus  # noqa: E402

from urc.correction.engine import RussianCorrectionEngine  # noqa: E402
from urc.correction.lt_client import LanguageToolClient  # noqa: E402
from urc.models import CorrectionOptions  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lt-url", default="http://127.0.0.1:8123")
    parser.add_argument("--no-lt", action="store_true")
    parser.add_argument("--json", default="")
    args = parser.parse_args()

    client = None
    if not args.no_lt:
        candidate = LanguageToolClient(args.lt_url)
        if candidate.health():
            client = candidate
        else:
            print(f"LanguageTool недоступен по {args.lt_url}; используется слой правил")

    engine = RussianCorrectionEngine(client)
    options = CorrectionOptions()
    cases = load_corpus()
    if client is None:
        cases = [case for case in cases if case["engine"] == "rules"]

    per_category: dict[str, Counter] = defaultdict(Counter)
    failures = []
    durations = []
    for case in cases:
        result = engine.correct(case["input"], options)
        durations.append(result.duration_ms)
        ok = result.corrected == case["expected"] and result.error is None
        per_category[case["category"]]["total"] += 1
        if ok:
            per_category[case["category"]]["passed"] += 1
        else:
            per_category[case["category"]]["failed"] += 1
            failures.append(
                {
                    "id": case["id"],
                    "category": case["category"],
                    "kind": case["kind"],
                    "input": case["input"],
                    "expected": case["expected"],
                    "actual": result.corrected,
                }
            )

    total = len(cases)
    passed = total - len(failures)
    false_changes = [item for item in failures if item["kind"] == "preserve"]
    missed = [item for item in failures if item["kind"] == "fix"]
    print(f"Кейсов: {total}; пройдено: {passed} ({passed / total * 100:.1f}%)")
    print(f"Пропущенные ошибки: {len(missed)}; ложные изменения: {len(false_changes)}")
    if durations:
        print(
            f"Скорость: среднее {sum(durations) / len(durations):.0f} мс, "
            f"максимум {max(durations)} мс"
        )
    print("\nПо категориям:")
    for category in sorted(per_category):
        stats = per_category[category]
        print(
            f"  {category:22s} {stats['passed']:3d}/{stats['total']:3d}"
            f"  ошибок: {stats['failed']}"
        )
    if failures:
        print("\nРасхождения:")
        for item in failures:
            print(f"  [{item['id']} {item['category']} {item['kind']}]")
            print(f"    вход:    {item['input']!r}")
            print(f"    ожидание:{item['expected']!r}")
            print(f"    факт:   {item['actual']!r}")
    if args.json:
        Path(args.json).write_text(
            json.dumps(
                {
                    "total": total,
                    "passed": passed,
                    "missed": missed,
                    "false_changes": false_changes,
                    "durations_ms": durations,
                    "per_category": {name: dict(stats) for name, stats in per_category.items()},
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"\nJSON-отчёт: {args.json}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
