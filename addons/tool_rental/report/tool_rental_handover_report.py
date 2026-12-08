from odoo import api, models
from odoo.exceptions import UserError


class ToolRentalHandoverReport(models.AbstractModel):
    _name = "report.tool_rental.report_tool_rental_handover"
    _description = "Tool Handover Act"

    @api.model
    def _get_report_values(self, docids, data=None):
        orders = self.env["tool.rental.order"].browse(docids)
        not_handed_over = orders.filtered(lambda o: o.state in ("draft", "cancelled"))
        if not_handed_over:
            raise UserError(
                self.env._(
                    "The handover act exists only for handed over orders: %(orders)s",
                    orders=", ".join(not_handed_over.mapped("name")),
                )
            )
        return {
            "doc_ids": docids,
            "doc_model": "tool.rental.order",
            "docs": orders,
        }
