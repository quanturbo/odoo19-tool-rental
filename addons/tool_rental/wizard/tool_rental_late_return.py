from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ToolRentalLateReturn(models.TransientModel):
    _name = "tool.rental.late.return"
    _description = "Late Return"

    order_id = fields.Many2one(
        "tool.rental.order", required=True, readonly=True, ondelete="cascade"
    )
    currency_id = fields.Many2one(related="order_id.currency_id")
    date_planned_return = fields.Date(related="order_id.date_planned_return", readonly=True)
    date_actual_return = fields.Date(
        string="Actual Return", required=True, default=fields.Date.context_today
    )
    overdue_days = fields.Integer(compute="_compute_overdue_days")
    fine_amount = fields.Monetary(compute="_compute_fine_amount")

    @api.depends("date_actual_return", "order_id.date_planned_return")
    def _compute_overdue_days(self):
        for wizard in self:
            if wizard.date_actual_return and wizard.order_id.date_planned_return:
                delta = wizard.date_actual_return - wizard.order_id.date_planned_return
                wizard.overdue_days = max(delta.days, 0)
            else:
                wizard.overdue_days = 0

    @api.depends("overdue_days", "order_id.line_ids.daily_rate")
    def _compute_fine_amount(self):
        for wizard in self:
            if wizard.order_id:
                wizard.fine_amount = wizard.overdue_days * wizard.order_id._fine_daily_rate()
            else:
                wizard.fine_amount = 0.0

    @api.constrains("date_actual_return", "order_id")
    def _check_date_actual_return(self):
        today = fields.Date.context_today(self)
        for wizard in self:
            if wizard.date_actual_return < wizard.order_id.date_start:
                raise ValidationError(
                    self.env._("The return date cannot be earlier than the handover date.")
                )
            if wizard.date_actual_return > today:
                raise ValidationError(self.env._("The return date cannot be in the future."))

    def action_confirm(self):
        self.ensure_one()
        self.order_id._do_return(self.date_actual_return, fine_days=self.overdue_days)
        return {"type": "ir.actions.act_window_close"}
