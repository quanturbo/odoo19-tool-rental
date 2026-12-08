from datetime import date

from freezegun import freeze_time

from odoo.exceptions import ValidationError
from odoo.tests import Form

from .common import ToolRentalCommon


class TestLateReturn(ToolRentalCommon):
    def setUp(self):
        super().setUp()
        self.order = self._create_order(
            self.drill | self.saw, days=3, date_start="2026-03-02", date_planned_return="2026-03-05"
        )
        self.order.action_rent()
        self.order._register_payment("tx_late_return")

    def _open_wizard(self, actual_date):
        action = self.order.action_return()
        self.assertEqual(action["res_model"], "tool.rental.late.return")
        Wizard = self.env[action["res_model"]].with_user(self.rental_user)
        with Form(Wizard.with_context(**action["context"])) as wizard:
            wizard.date_actual_return = actual_date
        return wizard.record

    @freeze_time("2026-03-10")
    def test_late_return_fine(self):
        wizard = self._open_wizard(date(2026, 3, 9))
        # 4 days late, 1.5 x (100 + 250) per day
        self.assertEqual(wizard.overdue_days, 4)
        self.assertEqual(wizard.fine_amount, 2100)
        wizard.action_confirm()

        self.assertEqual(self.order.state, "returned")
        self.assertEqual(self.order.date_actual_return, date(2026, 3, 9))
        fine = self.order.line_ids.filtered("is_fine")
        self.assertEqual(len(fine), 1)
        self.assertFalse(fine.item_id)
        self.assertEqual(fine.days, 4)
        self.assertEqual(fine.daily_rate, 525)
        self.assertEqual(fine.subtotal, 2100)
        self.assertEqual(self.order.amount_total, 3 * 350 + 2100)
        self.assertTrue(self.drill.is_available)

    @freeze_time("2026-03-10")
    def test_on_time_return_through_wizard(self):
        wizard = self._open_wizard(date(2026, 3, 5))
        self.assertEqual(wizard.overdue_days, 0)
        self.assertEqual(wizard.fine_amount, 0)
        wizard.action_confirm()

        self.assertEqual(self.order.state, "returned")
        self.assertEqual(self.order.date_actual_return, date(2026, 3, 5))
        self.assertFalse(self.order.line_ids.filtered("is_fine"))
        self.assertEqual(self.order.amount_total, 3 * 350)

    @freeze_time("2026-03-10")
    def test_actual_date_bounds(self):
        Wizard = self.env["tool.rental.late.return"].with_user(self.rental_user)
        for wrong_date in (date(2026, 3, 1), date(2026, 3, 11)):
            with self.assertRaises(ValidationError):
                Wizard.create({"order_id": self.order.id, "date_actual_return": wrong_date})
        self.assertEqual(self.order.state, "paid")
