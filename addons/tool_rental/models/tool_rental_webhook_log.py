from odoo import fields, models


class ToolRentalWebhookLog(models.Model):
    _name = "tool.rental.webhook.log"
    _description = "Payment Webhook Log"
    _order = "id desc"
    _rec_name = "transaction_id"

    transaction_id = fields.Char(index=True)
    order_ref = fields.Char(string="Order Reference")
    order_id = fields.Many2one("tool.rental.order", ondelete="set null")
    result = fields.Selection(
        [
            ("success", "Processed"),
            ("duplicate", "Duplicate"),
            ("ignored", "Ignored"),
            ("invalid_signature", "Invalid Signature"),
            ("bad_request", "Bad Request"),
            ("not_found", "Order Not Found"),
            ("amount_mismatch", "Amount Mismatch"),
            ("conflict", "Conflict"),
        ],
        required=True,
    )
    http_status = fields.Integer(string="HTTP Status")
    message = fields.Char()
