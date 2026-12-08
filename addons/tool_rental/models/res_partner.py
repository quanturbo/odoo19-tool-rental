from odoo import fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    rental_order_count = fields.Integer(
        compute="_compute_rental_order_count", groups="tool_rental.group_tool_rental_user"
    )

    def _compute_rental_order_count(self):
        Order = self.env["tool.rental.order"]
        for partner in self:
            if partner._origin.id:
                partner.rental_order_count = Order.search_count(
                    [("partner_id", "child_of", partner._origin.id)]
                )
            else:
                partner.rental_order_count = 0

    def action_view_rental_orders(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "tool_rental.action_tool_rental_order"
        )
        action["domain"] = [("partner_id", "child_of", self.id)]
        action["context"] = {"default_partner_id": self.id}
        return action
