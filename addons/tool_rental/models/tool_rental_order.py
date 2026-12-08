from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import format_date, formatLang

OVERDUE_ACTIVITY = "tool_rental.mail_activity_type_overdue"
LATE_FINE_MULTIPLIER = 1.5
# changed only by the order buttons, the cron and the payment webhook
PROTECTED_FIELDS = frozenset(
    {
        "name",
        "state",
        "is_overdue",
        "date_actual_return",
        "payment_transaction_id",
        "payment_date",
        "amount_total",
    }
)


def without_default_context(records, fnames):
    """Drop context defaults of fnames: they are applied after create() has checked vals."""
    if records.env.su:
        return records
    context = {
        key: value
        for key, value in records.env.context.items()
        if not (key.startswith("default_") and key.removeprefix("default_") in fnames)
    }
    return records.with_env(records.env(context=context))


class ToolRentalOrder(models.Model):
    _name = "tool.rental.order"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _description = "Tool Rental Order"
    _order = "date_start desc, id desc"

    name = fields.Char(
        string="Number",
        readonly=True,
        copy=False,
        default=lambda self: self.env._("New"),
        index=True,
    )
    partner_id = fields.Many2one("res.partner", string="Customer", required=True, tracking=True)
    user_id = fields.Many2one(
        "res.users",
        string="Responsible",
        required=True,
        default=lambda self: self.env.user,
        domain=[("share", "=", False)],
        tracking=True,
    )
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company
    )
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id", store=True)
    date_start = fields.Date(
        string="Handover Date", required=True, default=fields.Date.context_today, tracking=True
    )
    date_planned_return = fields.Date(string="Planned Return", required=True, tracking=True)
    date_actual_return = fields.Date(
        string="Actual Return", readonly=True, copy=False, tracking=True
    )
    rental_days = fields.Integer(compute="_compute_rental_days")
    line_ids = fields.One2many("tool.rental.order.line", "order_id", string="Tools", copy=True)
    amount_total = fields.Monetary(
        string="Total", compute="_compute_amount_total", store=True, tracking=True
    )
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("rented", "Rented"),
            ("paid", "Paid"),
            ("returned", "Returned"),
            ("cancelled", "Cancelled"),
        ],
        string="Status",
        default="draft",
        required=True,
        readonly=True,
        copy=False,
        tracking=True,
        index=True,
        group_expand=True,
    )
    is_overdue = fields.Boolean(string="Overdue", readonly=True, copy=False, tracking=True)
    payment_transaction_id = fields.Char(readonly=True, copy=False)
    payment_date = fields.Datetime(readonly=True, copy=False)
    note = fields.Text(string="Notes")

    _name_uniq = models.Constraint("UNIQUE(name)", "The order number must be unique.")
    _payment_transaction_uniq = models.Constraint(
        "UNIQUE(payment_transaction_id)", "This payment transaction is already registered."
    )

    @api.depends("date_start", "date_planned_return")
    def _compute_rental_days(self):
        for order in self:
            if order.date_start and order.date_planned_return:
                order.rental_days = max((order.date_planned_return - order.date_start).days, 1)
            else:
                order.rental_days = 0

    @api.depends("line_ids.subtotal")
    def _compute_amount_total(self):
        for order in self:
            order.amount_total = sum(order.line_ids.mapped("subtotal"))

    @api.constrains("date_start", "date_planned_return")
    def _check_dates(self):
        for order in self:
            if order.date_planned_return < order.date_start:
                raise ValidationError(
                    self.env._("The planned return date cannot be earlier than the handover date.")
                )

    @api.model_create_multi
    def create(self, vals_list):
        self = without_default_context(self, PROTECTED_FIELDS)
        for vals in vals_list:
            self._check_protected_fields(
                key
                for key, value in vals.items()
                if key in PROTECTED_FIELDS and value and not (key == "state" and value == "draft")
            )
            if not vals.get("name"):
                date = fields.Date.to_date(vals.get("date_start")) or fields.Date.context_today(
                    self
                )
                vals["name"] = self.env["ir.sequence"].next_by_code(
                    "tool.rental.order", sequence_date=date
                )
        return super().create(vals_list)

    def write(self, vals):
        self._check_protected_fields(vals)
        res = super().write(vals)
        if "date_planned_return" in vals:
            today = fields.Date.context_today(self)
            back_in_time = self.filtered(lambda o: o.is_overdue and o.date_planned_return >= today)
            if back_in_time:
                back_in_time._write_protected({"is_overdue": False})
                back_in_time.activity_feedback([OVERDUE_ACTIVITY])
        return res

    def _check_protected_fields(self, fnames):
        protected = PROTECTED_FIELDS.intersection(fnames)
        if protected and not self.env.su:
            raise AccessError(
                self.env._(
                    "Only the order buttons and the payment can change: %(fields)s",
                    fields=", ".join(
                        self._fields[fname]._description_string(self.env)
                        for fname in sorted(protected)
                    ),
                )
            )

    def _write_protected(self, vals):
        self.check_access("write")
        # sudo: plain writes of these fields are refused (_check_protected_fields),
        # the caller has checked the state and the group, the uid and the tracking author stay
        return self.sudo().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_active(self):
        if self.filtered(lambda o: o.state not in ("draft", "cancelled")):
            raise UserError(self.env._("Only draft or cancelled orders can be deleted."))

    def action_rent(self):
        if self.filtered(lambda o: o.state != "draft"):
            raise UserError(self.env._("Only draft orders can be handed over."))
        for order in self:
            tool_lines = order.line_ids.filtered(lambda line: not line.is_fine)
            if not tool_lines:
                raise UserError(
                    self.env._(
                        "Add at least one tool to %(order)s before handing it over.",
                        order=order.name,
                    )
                )
            archived = tool_lines.item_id.filtered(lambda item: not item.active)
            if archived:
                raise UserError(
                    self.env._(
                        "Archived tools cannot be handed over: %(tools)s",
                        tools=", ".join(archived.mapped("display_name")),
                    )
                )
        # sudo: other users' orders are hidden by the record rule
        busy_lines = (
            self.env["tool.rental.order.line"]
            .sudo()
            .search(
                [
                    ("item_id", "in", self.line_ids.item_id.ids),
                    ("state", "in", ("rented", "paid")),
                    ("order_id", "not in", self.ids),
                ]
            )
        )
        if busy_lines:
            raise UserError(
                self.env._(
                    "These tools are already rented out in another order: %(tools)s",
                    tools=", ".join(
                        f"{line.item_id.display_name} ({line.order_id.name})" for line in busy_lines
                    ),
                )
            )
        self._write_protected({"state": "rented"})
        return True

    def action_return(self):
        self.ensure_one()
        if self.state != "paid":
            raise UserError(self.env._("Only paid orders can be returned."))
        today = fields.Date.context_today(self)
        if today > self.date_planned_return:
            return self._get_late_return_action()
        self._do_return(today)
        return True

    def action_open_late_return(self):
        self.ensure_one()
        if self.state != "paid":
            raise UserError(self.env._("Only paid orders can be returned."))
        return self._get_late_return_action()

    def _get_late_return_action(self):
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "tool_rental.action_tool_rental_late_return"
        )
        action["context"] = {"default_order_id": self.id}
        return action

    def _do_return(self, return_date, fine_days=0):
        self.ensure_one()
        if self.state != "paid":
            raise UserError(self.env._("Only paid orders can be returned."))
        self._write_protected(
            {"state": "returned", "date_actual_return": return_date, "is_overdue": False}
        )
        if fine_days > 0:
            # sudo: lines are locked after handover
            self.env["tool.rental.order.line"].sudo().create(
                {
                    "order_id": self.id,
                    "is_fine": True,
                    "name": self.env._("Late return fine (%(days)s days overdue)", days=fine_days),
                    "days": fine_days,
                    "daily_rate": self._fine_daily_rate(),
                    "sequence": 1000,
                }
            )
        self.activity_feedback([OVERDUE_ACTIVITY])

    def action_cancel(self):
        if not self.env.su and not self.env.user.has_group("tool_rental.group_tool_rental_manager"):
            raise AccessError(self.env._("Only rental managers can cancel orders."))
        if self.filtered(lambda o: o.state not in ("draft", "rented")):
            raise UserError(self.env._("Only draft or rented orders can be cancelled."))
        self._write_protected({"state": "cancelled", "is_overdue": False})
        self.activity_feedback([OVERDUE_ACTIVITY])
        return True

    def _register_payment(self, transaction_id):
        self.ensure_one()
        if self.state != "rented":
            raise UserError(self.env._("Only rented orders can be paid."))
        self._write_protected(
            {
                "state": "paid",
                "payment_transaction_id": transaction_id,
                "payment_date": fields.Datetime.now(),
            }
        )
        self.message_post(
            body=self.env._(
                "Payment received: %(amount)s (transaction %(transaction)s).",
                amount=formatLang(self.env, self.amount_total, currency_obj=self.currency_id),
                transaction=transaction_id,
            ),
            subtype_xmlid="mail.mt_note",
        )

    def _fine_daily_rate(self):
        self.ensure_one()
        rates = self.line_ids.filtered(lambda line: not line.is_fine).mapped("daily_rate")
        return LATE_FINE_MULTIPLIER * sum(rates)

    @api.model
    def _cron_mark_overdue(self):
        today = fields.Date.context_today(self)
        orders = self.search(
            [
                ("state", "in", ("rented", "paid")),
                ("date_planned_return", "<", today),
                ("is_overdue", "=", False),
            ]
        )
        orders._write_protected({"is_overdue": True})
        for order in orders:
            env = order.with_context(lang=order.user_id.lang).env
            order.activity_schedule(
                OVERDUE_ACTIVITY,
                date_deadline=today,
                summary=env._("Rental overdue"),
                note=env._(
                    "Order %(order)s of %(partner)s was due back on %(date)s.",
                    order=order.name,
                    partner=order.partner_id.display_name,
                    date=format_date(env, order.date_planned_return),
                ),
                user_id=order.user_id.id,
            )
