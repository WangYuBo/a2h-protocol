"""Deterministic mutation fuzzing for validator robustness."""

from __future__ import annotations

import copy
import random
import unittest
from typing import Any

from a2h import ProtocolError, validate_intent, validate_message
from a2h.demo import build_happy_path, load_intents
from a2h.session import validate_transcript

EDGE_VALUES: list[Any] = [
    None,
    True,
    False,
    0,
    1,
    -1,
    1.5,
    "",
    "x",
    "skills.*",
    "contact.email",
    "2026-12-26T00:00:00Z",
    "2026-12-26 00:00:00Z",
    "20261226T000000Z",
    "0001-01-01T00:00:00+14:00",
    "9999-12-31T23:59:59-14:00",
    "9999-12-31T23:59:59-99:99",
    [],
    [None],
    {},
    {"unexpected": 1},
]


def _paths(value: Any, prefix: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    result: list[tuple[Any, ...]] = [prefix]
    if isinstance(value, dict):
        for key, item in value.items():
            result.extend(_paths(item, prefix + (key,)))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            result.extend(_paths(item, prefix + (index,)))
    return result


def _containers(value: Any) -> list[tuple[Any, ...]]:
    result: list[tuple[Any, ...]] = []
    if isinstance(value, (dict, list)):
        result.append(())
    if isinstance(value, dict):
        for key, item in value.items():
            for item_path in _containers(item):
                result.append((key,) + item_path)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            for item_path in _containers(item):
                result.append((index,) + item_path)
    return result


def _get(document: Any, path: tuple[Any, ...]) -> Any:
    node = document
    for part in path:
        node = node[part]
    return node


def _mutate(
    rng: random.Random, document: Any, max_operations: int = 3
) -> Any:
    mutated = copy.deepcopy(document)
    for _ in range(rng.randint(1, max_operations)):
        paths = [path for path in _paths(mutated) if path]
        if not paths:
            break
        path = rng.choice(paths)
        parent = _get(mutated, path[:-1])
        key = path[-1]
        roll = rng.random()
        if roll < 0.35:
            if isinstance(parent, dict):
                del parent[key]
            else:
                parent.pop(key)
        elif roll < 0.9:
            parent[key] = copy.deepcopy(rng.choice(EDGE_VALUES))
        else:
            containers = _containers(mutated)
            container = _get(mutated, rng.choice(containers))
            if isinstance(container, dict):
                container[f"unexpected_{rng.randint(0, 9)}"] = copy.deepcopy(
                    rng.choice(EDGE_VALUES)
                )
            else:
                container.append(copy.deepcopy(rng.choice(EDGE_VALUES)))
    return mutated


class FuzzRobustnessTests(unittest.TestCase):
    def _assert_only_protocol_errors(
        self, label: str, validator: Any, document: Any
    ) -> None:
        try:
            validator(document)
        except ProtocolError:
            pass
        except Exception as exc:  # noqa: BLE001 - fuzzing reports unexpected types
            self.fail(
                f"{label} raised {type(exc).__name__}: {exc}\n"
                f"document={document!r}"
            )

    def test_mutated_messages_never_crash_validator(self) -> None:
        rng = random.Random(20261227)
        messages = build_happy_path()
        for iteration in range(300):
            original = rng.choice(messages)
            candidate = _mutate(rng, original)
            self._assert_only_protocol_errors(
                f"message iteration {iteration}", validate_message, candidate
            )

    def test_mutated_transcripts_never_crash_validator(self) -> None:
        rng = random.Random(20261228)
        transcripts = [build_happy_path()]
        for iteration in range(250):
            base = rng.choice(transcripts)
            prefix = base[: rng.randint(1, len(base))]
            candidate = _mutate(rng, prefix, max_operations=4)
            self._assert_only_protocol_errors(
                f"transcript iteration {iteration}",
                validate_transcript,
                candidate,
            )

    def test_mutated_intents_never_crash_validator(self) -> None:
        rng = random.Random(20261229)
        job, candidate_intent = load_intents()
        for iteration in range(300):
            original = rng.choice([job, candidate_intent])
            candidate = _mutate(rng, original)
            self._assert_only_protocol_errors(
                f"intent iteration {iteration}", validate_intent, candidate
            )


class TimestampEdgeCaseTests(unittest.TestCase):
    def test_timezone_conversion_overflow_is_a_protocol_error(self) -> None:
        for value in (
            "0001-01-01T00:00:00+14:00",
            "9999-12-31T23:59:59-14:00",
        ):
            with self.subTest(value=value):
                messages = build_happy_path()
                messages[0]["sent_at"] = value
                with self.assertRaises(ProtocolError) as caught:
                    validate_transcript(messages)
                self.assertEqual(caught.exception.code, "invalid_timestamp")

    def test_non_rfc3339_timestamps_are_rejected(self) -> None:
        for value in (
            "20261225T000000Z",
            "2026-12-25 00:00:00Z",
            "2026-12-25T00:00:00",
        ):
            with self.subTest(value=value):
                messages = build_happy_path()
                messages[0]["sent_at"] = value
                with self.assertRaises(ProtocolError) as caught:
                    validate_transcript(messages)
                self.assertEqual(caught.exception.code, "invalid_timestamp")


if __name__ == "__main__":
    unittest.main()
