import unittest

from gensmbios_auto.models import AcceptancePolicy, SerialStatus


class AcceptancePolicyTests(unittest.TestCase):
    def test_safe_unused_accepts_only_purchase_date_unvalidated(self):
        policy = AcceptancePolicy.SAFE_UNUSED
        self.assertFalse(policy.accepts(SerialStatus.INVALID))
        self.assertTrue(policy.accepts(SerialStatus.PURCHASE_DATE_UNVALIDATED))
        self.assertFalse(policy.accepts(SerialStatus.REGISTERED))
        self.assertFalse(policy.accepts(SerialStatus.UNKNOWN))

    def test_strict_policies_accept_only_their_named_state(self):
        self.assertTrue(AcceptancePolicy.INVALID_ONLY.accepts(SerialStatus.INVALID))
        self.assertFalse(
            AcceptancePolicy.INVALID_ONLY.accepts(
                SerialStatus.PURCHASE_DATE_UNVALIDATED
            )
        )
        self.assertTrue(
            AcceptancePolicy.PURCHASE_DATE.accepts(
                SerialStatus.PURCHASE_DATE_UNVALIDATED
            )
        )
        self.assertFalse(AcceptancePolicy.PURCHASE_DATE.accepts(SerialStatus.INVALID))


if __name__ == "__main__":
    unittest.main()
