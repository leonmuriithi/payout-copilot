import unittest

from app.domain.invoice import (InvalidTransition, PermissionDenied, Status,
                                authorise_transition, has_role)


class TransitionTests(unittest.TestCase):
    def test_legal_transitions(self):
        authorise_transition(Status.SUBMITTED, Status.APPROVED, "finance")
        authorise_transition(Status.SUBMITTED, Status.REJECTED, "finance")
        authorise_transition(Status.APPROVED, Status.PAID, "finance")
        authorise_transition("FLAGGED", "REJECTED", "finance")        # strings accepted

    def test_illegal_transitions(self):
        for current, target in [(Status.SUBMITTED, Status.PAID), (Status.PAID, Status.APPROVED),
                                (Status.REJECTED, Status.APPROVED), (Status.APPROVED, Status.SUBMITTED)]:
            with self.assertRaises(InvalidTransition, msg=f"{current}->{target}"):
                authorise_transition(current, target, "admin")

    def test_viewer_cannot_decide_anything(self):
        with self.assertRaises(PermissionDenied):
            authorise_transition(Status.SUBMITTED, Status.APPROVED, "viewer")

    def test_approving_a_flagged_invoice_needs_admin(self):
        with self.assertRaises(PermissionDenied):
            authorise_transition(Status.FLAGGED, Status.APPROVED, "finance")
        authorise_transition(Status.FLAGGED, Status.APPROVED, "admin")

    def test_role_hierarchy(self):
        self.assertTrue(has_role("admin", "finance"))
        self.assertTrue(has_role("finance", "finance"))
        self.assertFalse(has_role("viewer", "finance"))
        self.assertFalse(has_role("unknown", "viewer"))


if __name__ == "__main__":
    unittest.main()
