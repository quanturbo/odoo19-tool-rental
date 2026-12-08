from freezegun import freeze_time
from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import mute_logger

from .common import ToolRentalCommon


class TestRentalOrder(ToolRentalCommon):
    def test_amount_total(self):
        order = self._create_order(self.drill | self.saw, days=3)
        self.assertEqual(order.amount_total, 3 * 100 + 3 * 250)

        drill_line = order.line_ids.filtered(lambda line: line.item_id == self.drill)
        drill_line.days = 5
        self.assertEqual(drill_line.subtotal, 500)
        self.assertEqual(order.amount_total, 5 * 100 + 3 * 250)

        order.line_ids = [Command.create({"item_id": self.mixer.id, "days": 2})]
        self.assertEqual(order.amount_total, 5 * 100 + 3 * 250 + 2 * 400)

        drill_line.unlink()
        self.assertEqual(order.amount_total, 3 * 250 + 2 * 400)

    def test_order_numbering(self):
        first = self._create_order(self.drill, date_start="2039-05-10")
        second = self._create_order(self.saw, date_start="2039-11-20")
        next_year = self._create_order(self.mixer, date_start="2040-01-05")
        self.assertRegex(first.name, r"^RENT/2039/\d{4}$")
        self.assertEqual(int(second.name[-4:]), int(first.name[-4:]) + 1)
        self.assertEqual(next_year.name, "RENT/2040/0001")

    def test_planned_return_before_handover(self):
        with self.assertRaises(ValidationError):
            self._create_order(
                self.drill, date_start="2026-03-10", date_planned_return="2026-03-09"
            )
        order = self._create_order(
            self.drill, date_start="2026-03-10", date_planned_return="2026-03-10"
        )
        with self.assertRaises(ValidationError):
            order.date_planned_return = "2026-03-01"

    @mute_logger("odoo.sql_db")
    def test_inventory_number_unique(self):
        with self.assertRaises(IntegrityError):
            self.env["tool.rental.item"].create(
                {"name": "Another drill", "inventory_number": "TST-001", "daily_rate": 90}
            )

    def test_double_rent_forbidden(self):
        first = self._create_order(self.drill)
        second = self._create_order(self.drill | self.saw, user=self.rental_user_2)
        first.action_rent()
        self.assertFalse(self.drill.is_available)
        self.assertTrue(self.saw.is_available)

        with self.assertRaises(UserError) as error:
            second.action_rent()
        self.assertIn(first.name, str(error.exception))
        self.assertEqual(second.state, "draft")

        first._register_payment("tx_double_rent")
        with self.assertRaises(UserError):
            second.action_rent()

        with freeze_time(first.date_planned_return):
            first.action_return()
        self.assertEqual(first.state, "returned")
        self.assertTrue(self.drill.is_available)
        second.action_rent()
        self.assertEqual(second.state, "rented")

    @mute_logger("odoo.sql_db")
    def test_double_rent_blocked_in_database(self):
        first = self._create_order(self.drill)
        second = self._create_order(self.drill)
        first.action_rent()
        with self.assertRaises(IntegrityError):
            second.sudo().write({"state": "rented"})
            self.env.flush_all()

    def test_state_guards(self):
        order = self._create_order(self.drill)
        with self.assertRaises(UserError):
            order.action_return()
        with self.assertRaises(UserError):
            order.action_open_late_return()

        order.action_rent()
        with self.assertRaises(UserError):
            order.action_rent()
        with self.assertRaises(UserError):
            order.action_return()

        order._register_payment("tx_guards")
        with self.assertRaises(UserError):
            order._register_payment("tx_guards_again")
        with self.assertRaises(UserError):
            order.with_user(self.manager).action_cancel()

        with freeze_time(order.date_planned_return):
            order.action_return()
        for action in (order.action_rent, order.action_return):
            with self.assertRaises(UserError):
                action()

    def test_cancel_reserved_to_managers(self):
        order = self._create_order(self.drill)
        with self.assertRaises(AccessError):
            order.action_cancel()
        order.action_rent()
        with self.assertRaises(AccessError):
            order.action_cancel()
        self.assertEqual(order.state, "rented")

        order.with_user(self.manager).action_cancel()
        self.assertEqual(order.state, "cancelled")
        with self.assertRaises(UserError):
            order.action_rent()

    def test_status_fields_closed_to_plain_writes(self):
        order = self._create_order(self.drill)
        order.action_rent()
        for vals in (
            {"state": "cancelled"},
            {"state": "draft"},
            {"state": "paid", "payment_transaction_id": "tx_fake"},
            {"is_overdue": True},
            {"amount_total": 1},
            {"name": "RENT/2026/9999"},
        ):
            with self.assertRaises(AccessError, msg=vals):
                order.write(vals)
        with self.assertRaises(AccessError):
            order.with_user(self.manager).write({"state": "cancelled"})
        self.assertEqual(order.state, "rented")
        self.assertEqual(order.amount_total, 300)

        Order = self.env["tool.rental.order"].with_user(self.rental_user)
        vals = {
            "partner_id": self.customer.id,
            "date_start": "2026-03-02",
            "date_planned_return": "2026-03-05",
        }
        with self.assertRaises(AccessError):
            Order.create({**vals, "state": "paid"})
        draft = Order.create({**vals, "state": "draft"})
        with self.assertRaises(AccessError):
            draft.line_ids = [Command.create({"name": "Fine", "is_fine": True, "daily_rate": 1})]
        with self.assertRaises(AccessError):
            draft.line_ids = [Command.create({"item_id": self.saw.id, "state": "rented"})]

        # context defaults are applied after create() has checked vals
        sneaky = Order.with_context(
            default_state="paid", default_payment_transaction_id="tx_ctx", default_is_overdue=True
        ).create(vals)
        self.assertEqual(sneaky.state, "draft")
        self.assertFalse(sneaky.payment_transaction_id)
        self.assertFalse(sneaky.is_overdue)
        line = (
            self.env["tool.rental.order.line"]
            .with_user(self.rental_user)
            .with_context(default_is_fine=True, default_state="rented")
            .create({"order_id": sneaky.id, "item_id": self.saw.id})
        )
        self.assertFalse(line.is_fine)
        self.assertEqual(line.state, "draft")

    def test_duplicate_tool(self):
        first, second = self.drill.copy(), self.drill.copy()
        self.assertEqual(first.inventory_number, "TST-001 (copy)")
        self.assertEqual(second.inventory_number, "TST-001 (copy) 2")
        self.assertTrue(first.is_available)

    def test_handover_act_only_for_handed_over_orders(self):
        order = self._create_order(self.drill)
        Report = self.env["ir.actions.report"].with_user(self.rental_user)
        report = "tool_rental.action_report_tool_rental_handover"
        with self.assertRaises(UserError):
            Report._render_qweb_html(report, order.ids)
        order.action_rent()
        html, _ = Report._render_qweb_html(report, order.ids)
        self.assertIn(order.name, html.decode())
        self.assertIn("[TST-001] Hammer drill", html.decode())
        order.with_user(self.manager).action_cancel()
        with self.assertRaises(UserError):
            Report._render_qweb_html(report, order.ids)

    def test_lines_locked_after_handover(self):
        order = self._create_order(self.drill)
        order.action_rent()
        with self.assertRaises(UserError):
            order.line_ids.days = 10
        with self.assertRaises(UserError):
            order.line_ids = [Command.create({"item_id": self.saw.id, "days": 1})]
        with self.assertRaises(UserError):
            order.line_ids.unlink()
        self.assertEqual(order.amount_total, 300)
