from odoo.exceptions import AccessError

from .common import ToolRentalCommon


class TestRentalAccess(ToolRentalCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site_contact = cls.env["res.partner"].create(
            {"name": "Site foreman", "parent_id": cls.customer.id}
        )

    def setUp(self):
        super().setUp()
        self.own_order = self._create_order(self.drill)
        self.other_order = self._create_order(self.saw, user=self.rental_user_2)

    def test_user_sees_only_own_orders(self):
        Order = self.env["tool.rental.order"]
        orders = self.own_order | self.other_order
        self.assertEqual(
            Order.with_user(self.rental_user).search([("id", "in", orders.ids)]), self.own_order
        )
        self.assertEqual(Order.with_user(self.manager).search([("id", "in", orders.ids)]), orders)
        with self.assertRaises(AccessError):
            self.other_order.with_user(self.rental_user).read(["name"])
        with self.assertRaises(AccessError):
            self.other_order.with_user(self.rental_user).note = "Not mine"

        OrderLine = self.env["tool.rental.order.line"]
        self.assertEqual(
            OrderLine.with_user(self.rental_user).search([("order_id", "in", orders.ids)]),
            self.own_order.line_ids,
        )

    def test_only_manager_deletes_orders(self):
        with self.assertRaises(AccessError):
            self.own_order.with_user(self.rental_user).unlink()
        self.own_order.with_user(self.manager).unlink()
        self.assertFalse(self.own_order.exists())

    def test_partner_rental_count(self):
        foreman_order = self._create_order(self.mixer)
        foreman_order.partner_id = self.site_contact

        def count_for(partner, user):
            # the counter depends on the viewer through record rules, not on stored data
            partner.invalidate_recordset(["rental_order_count"])
            return partner.with_user(user).rental_order_count

        self.assertEqual(count_for(self.customer, self.rental_user), 2)
        self.assertEqual(count_for(self.customer, self.rental_user_2), 1)
        self.assertEqual(count_for(self.customer, self.manager), 3)
        self.assertEqual(count_for(self.site_contact, self.manager), 1)

        action = self.customer.with_user(self.manager).action_view_rental_orders()
        orders = self.env["tool.rental.order"].with_user(self.manager).search(action["domain"])
        self.assertEqual(orders, self.own_order | self.other_order | foreman_order)
        self.assertEqual(action["context"]["default_partner_id"], self.customer.id)
