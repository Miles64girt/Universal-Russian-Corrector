"""Local, private personal learning for the correction engine.

The package is deliberately small and dependency-free (SQLite from the standard
library only):

``context``
    bounded context keys — two neighbouring words, never a sentence;
``model``
    in-memory counters and the one confidence formula;
``gate``
    the yes/no decisions the correction engine asks for;
``ledger``
    what a correction changed and what became of it, in memory only;
``storage``
    the local SQLite base;
``service``
    glue: records feedback, feeds the model, answers statistics.

Public surface is :class:`LearningService` and :class:`LearningStats`.
"""
from .gate import PersonalGate
from .model import PersonalModel
from .service import LearningService, LearningStats

__all__ = [
    "LearningService",
    "LearningStats",
    "PersonalGate",
    "PersonalModel",
]
