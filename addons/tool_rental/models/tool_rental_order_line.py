from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .tool_rental_order import without_default_context

# the state follows the order, fine lines are added by the late return
LINE_PROTECTED_FIELDS = ("state", "is_fine")


class ToolRentalOrderLine(models.Model):
    _name = "tool.rental.order.line"
    _description = "Tool Rental Order Line"
    _order = "order_id, sequence, id"

    order_id = fields.Many2one("tool.rental.order", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    item_id = fields.Many2one("tool.rental.item", string="Tool", ondelete="restrict", index=True)
    name = fields.Char(
        string="Description",
        compute="_compute_name",
        store=True,
        readonly=False,
        precompute=True,
        required=True,
    )
    days = fields.Integer(required=True, default=1)
    daily_rate = fields.Monetary(
        compute="_compute_daily_rate", store=True, readonly=False, precompute=True
    )
    subtotal = fields.Monetary(compute="_compute_subtotal", store=True)
    is_fine = fields.Boolean(readonly=True, copy=False)
    currency_id = fields.Many2one("res.currency", related="order_id.currency_id")
    state = fields.Selection(related="order_id.state", store=True, index=True)

    _days_positive = models.Constraint("CHECK(days > 0)", "The number of days must be positive.")
    _item_required = models.Constraint(
        "CHECK(is_fine OR item_id IS NOT NULL)", "A rental line requires a tool."
    )
    _item_order_uniq = models.Constraint(
        "UNIQUE(order_id, item_id)", "A tool can only be added once per order."
    )
    _item_active_rental_uniq = models.UniqueIndex(
        "(item_id) WHERE state IN ('rented', 'paid') AND item_id IS NOT NULL",
        "This tool is already rented out in another active order.",
    )

    # name and rate are copied from the tool once,
    # later changes of the tool don't touch existing orders
    @api.depends("item_id")
    def _compute_name(self):
        for line in self:
            if line.item_id:
                line.name = line.item_id.display_name

    @api.depends("item_id")
    def _compute_daily_rate(self):
        for line in self:
            if line.item_id:
                line.daily_rate = line.item_id.daily_rate

    @api.depends("days", "daily_rate")
    def _compute_subtotal(self):
        for line in self:
            line.subtotal = line.days * line.daily_rate

    def _check_order_editable(self, orders):
        if not self.env.su and any(order.state != "draft" for order in orders):
            raise UserError(self.env._("Tools can only be changed while the order is a draft."))

    def _check_protected_fields(self, vals):
        if not self.env.su and any(vals.get(fname) for fname in LINE_PROTECTED_FIELDS):
            raise AccessError(self.env._("Fine lines and the line status cannot be set by hand."))

    @api.model_create_multi
    def create(self, vals_list):
        self = without_default_context(self, LINE_PROTECTED_FIELDS)
        for vals in vals_list:
            self._check_protected_fields(vals)
        order_ids = {vals["order_id"] for vals in vals_list if vals.get("order_id")}
        self._check_order_editable(self.env["tool.rental.order"].browse(order_ids))
        return super().create(vals_list)

    def write(self, vals):
        self._check_protected_fields(vals)
        self._check_order_editable(self.order_id)
        return super().write(vals)

    def unlink(self):
        self._check_order_editable(self.order_id)
        return super().unlink()

    def copy_data(self, default=None):
        vals_list = super().copy_data(default)
        # fine lines are not copied
        return [{} if line.is_fine else vals for line, vals in zip(self, vals_list, strict=True)]
