"""Regression checks for the previous format and M1 fail-closed behavior."""
import copy
import unittest

from a2h.m1_verify import ROW, verify_m1
from a2h import ProtocolError, validate_transcript
from helpers import happy, expect_error


class RegressionTests(unittest.TestCase):
    def test_causal_dates(self):
        for index in (1, 3, 6, 11, 12):
            messages = happy()[:index + 1]
            messages[-1]["sent_at"] = "2001-01-01T00:00:00Z"
            expect_error(self, messages, "causal_time")
        messages = happy()[:7]
        messages[-1]["sent_at"] = "2026-12-25T09:07:00Z"
        expect_error(self, messages, "causal_time")

    def test_retry_id_reserved(self):
        a, b = happy()[:2]
        retry = copy.deepcopy(a)
        retry["id"] = b["id"]
        self.assertEqual(validate_transcript([a, retry, retry]).duplicates, 2)
        expect_error(self, [a, retry, b], "duplicate_message_id")

    def test_m1_schema(self):
        ROW.check_schema(ROW.schema)
        with self.assertRaises(ProtocolError):
            verify_m1(b'{}\n', b'{}', 'demo')
