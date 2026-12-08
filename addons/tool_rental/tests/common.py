from datetime import timedelta

from odoo import Command, fields
from odoo.tests import TransactionCase, new_test_user


class ToolRentalCommon(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(
            context=dict(cls.env.context, tracking_disable=True, mail_create_nolog=True)
        )
        cls.customer = cls.env["res.partner"].create({"name": "Builder Ltd"})
        cls.rental_user = new_test_user(
            cls.env, login="rental_user", groups="tool_rental.group_tool_rental_user"
        )
        cls.rental_user_2 = new_test_user(
            cls.env, login="rental_user_2", groups="tool_rental.group_tool_rental_user"
        )
        cls.manager = new_test_user(
            cls.env, login="rental_manager", groups="tool_rental.group_tool_rental_manager"
        )
        Item = cls.env["tool.rental.item"]
        cls.drill = Item.create(
            {"name": "Hammer drill", "inventory_number": "TST-001", "daily_rate": 100}
        )
        cls.saw = Item.create(
            {"name": "Circular saw", "inventory_number": "TST-002", "daily_rate": 250}
        )
        cls.mixer = Item.create(
            {"name": "Concrete mixer", "inventory_number": "TST-003", "daily_rate": 400}
        )

    def _create_order(
        self, items, days=3, user=None, date_start="2026-03-02", date_planned_return=None
    ):
        user = user or self.rental_user
        date_start = fields.Date.to_date(date_start)
        if date_planned_return is None:
            date_planned_return = date_start + timedelta(days=days)
        return (
            self.env["tool.rental.order"]
            .with_user(user)
            .create(
                {
                    "partner_id": self.customer.id,
                    "user_id": user.id,
                    "date_start": date_start,
                    "date_planned_return": date_planned_return,
                    "line_ids": [
                        Command.create({"item_id": item.id, "days": days}) for item in items
                    ],
                }
            )
        )
