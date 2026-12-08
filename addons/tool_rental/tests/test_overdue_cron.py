from freezegun import freeze_time

from .common import ToolRentalCommon


@freeze_time("2026-03-10")
class TestOverdueCron(ToolRentalCommon):
    def setUp(self):
        super().setUp()
        self.overdue_type = self.env.ref("tool_rental.mail_activity_type_overdue")
        self.rented_late = self._create_order(self.drill, date_planned_return="2026-03-09")
        self.paid_late = self._create_order(
            self.saw, user=self.rental_user_2, date_planned_return="2026-03-06"
        )
        self.due_today = self._create_order(self.mixer, date_planned_return="2026-03-10")
        self.draft_late = self._create_order(self.drill, date_planned_return="2026-03-05")
        (self.rented_late | self.due_today).action_rent()
        self.paid_late.action_rent()
        self.paid_late._register_payment("tx_cron")

    def _overdue_activities(self, order):
        return self.env["mail.activity"].search(
            [
                ("res_model", "=", "tool.rental.order"),
                ("res_id", "=", order.id),
                ("activity_type_id", "=", self.overdue_type.id),
            ]
        )

    def _run_cron(self):
        self.env["tool.rental.order"]._cron_mark_overdue()

    def test_cron_flags_overdue_orders_once(self):
        self._run_cron()
        self.assertTrue(self.rented_late.is_overdue)
        self.assertTrue(self.paid_late.is_overdue)
        self.assertFalse(self.due_today.is_overdue)
        self.assertFalse(self.draft_late.is_overdue)

        for order in self.rented_late | self.paid_late:
            activity = self._overdue_activities(order)
            self.assertEqual(len(activity), 1)
            self.assertEqual(activity.user_id, order.user_id)
        self.assertFalse(self._overdue_activities(self.due_today))
        self.assertFalse(self._overdue_activities(self.draft_late))

        self._run_cron()
        self.assertEqual(len(self._overdue_activities(self.rented_late)), 1)
        self.assertEqual(len(self._overdue_activities(self.paid_late)), 1)

    def test_extending_planned_return_clears_overdue(self):
        self._run_cron()
        self.rented_late.date_planned_return = "2026-03-15"
        self.assertFalse(self.rented_late.is_overdue)
        self.assertFalse(self._overdue_activities(self.rented_late))

    def test_return_and_cancel_close_overdue_activity(self):
        self._run_cron()
        action = self.paid_late.action_return()
        self.env[action["res_model"]].with_user(self.rental_user_2).with_context(
            **action["context"]
        ).create({"date_actual_return": "2026-03-10"}).action_confirm()
        self.assertEqual(self.paid_late.state, "returned")
        self.assertFalse(self.paid_late.is_overdue)
        self.assertFalse(self._overdue_activities(self.paid_late))

        self.rented_late.with_user(self.manager).action_cancel()
        self.assertFalse(self.rented_late.is_overdue)
        self.assertFalse(self._overdue_activities(self.rented_late))
