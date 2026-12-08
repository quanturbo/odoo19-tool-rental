from odoo import api, fields, models


class ToolRentalItem(models.Model):
    _name = "tool.rental.item"
    _description = "Rental Tool"
    _order = "name, id"
    _rec_names_search = ["name", "inventory_number"]

    name = fields.Char(required=True)
    inventory_number = fields.Char(required=True, copy=False, index=True)
    daily_rate = fields.Monetary(required=True, currency_field="currency_id")
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company
    )
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id")
    active = fields.Boolean(default=True)
    order_line_ids = fields.One2many("tool.rental.order.line", "item_id", string="Rental History")
    is_available = fields.Boolean(
        string="Available",
        compute="_compute_is_available",
        search="_search_is_available",
        compute_sudo=True,
    )
    current_order_id = fields.Many2one(
        "tool.rental.order",
        compute="_compute_is_available",
        compute_sudo=True,
    )

    _inventory_number_uniq = models.Constraint(
        "UNIQUE(inventory_number)", "The inventory number must be unique."
    )
    _daily_rate_positive = models.Constraint(
        "CHECK(daily_rate >= 0)", "The daily rate cannot be negative."
    )

    def copy_data(self, default=None):
        vals_list = super().copy_data(default)
        # sudo: the number is unique in the whole table, whatever the user can see
        Item = self.sudo().with_context(active_test=False)
        taken = set()
        for item, vals in zip(self, vals_list, strict=True):
            if vals.get("inventory_number"):
                continue
            base = self.env._("%s (copy)", item.inventory_number)
            number, counter = base, 1
            while number in taken or Item.search_count([("inventory_number", "=", number)]):
                counter += 1
                number = f"{base} {counter}"
            taken.add(number)
            vals["inventory_number"] = number
        return vals_list

    @api.depends("name", "inventory_number")
    def _compute_display_name(self):
        for item in self:
            if item.inventory_number:
                item.display_name = f"[{item.inventory_number}] {item.name}"
            else:
                item.display_name = item.name

    # search instead of reading order_line_ids: its cache can be filtered by record rules
    @api.depends("order_line_ids.state")
    def _compute_is_available(self):
        active_lines = (
            self.env["tool.rental.order.line"]
            .sudo()
            .search([("item_id", "in", self._origin.ids), ("state", "in", ("rented", "paid"))])
        )
        order_by_item = {line.item_id.id: line.order_id for line in active_lines}
        for item in self:
            order = order_by_item.get(item._origin.id, self.env["tool.rental.order"])
            item.current_order_id = order
            item.is_available = not order

    def _search_is_available(self, operator, value):
        if operator != "in":
            return NotImplemented
        flags = {bool(v) for v in value}
        if len(flags) != 1:
            return [(1, "=", 1)] if flags else [(0, "=", 1)]
        busy = [("order_line_ids", "any!", [("state", "in", ("rented", "paid"))])]
        return ["!", *busy] if True in flags else busy
