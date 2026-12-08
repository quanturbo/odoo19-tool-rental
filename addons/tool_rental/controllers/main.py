import hashlib
import hmac
import json
import logging
import math

from odoo import SUPERUSER_ID, http
from odoo.exceptions import LockError
from odoo.http import request

_logger = logging.getLogger(__name__)


class ToolRentalWebhook(http.Controller):
    @http.route(
        "/tool_rental/webhook/payment",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def payment_webhook(self, **kwargs):
        body = request.httprequest.get_data()
        payload, error = self._parse_payload(body)
        log_vals = {
            "transaction_id": self._text(payload.get("transaction_id")),
            "order_ref": self._text(payload.get("order_ref")),
        }

        # sudo: the public user can't read system parameters,
        # the secret is needed to check the signature
        secret = request.env["ir.config_parameter"].sudo().get_param("tool_rental.webhook_secret")
        signature = request.httprequest.headers.get("X-Signature")
        if not secret or not self._check_signature(secret, body, signature):
            return self._respond(
                log_vals, 401, "invalid_signature", "Invalid or missing signature."
            )
        if error:
            return self._respond(log_vals, 400, "bad_request", error)
        return self._process_payment(payload, log_vals)

    def _process_payment(self, payload, log_vals):
        # sudo: the payment service has no Odoo user, the HMAC signature is the auth.
        # Runs as OdooBot, who also signs the chatter note.
        env = request.env(user=SUPERUSER_ID, su=True)
        order_ref = payload["order_ref"]
        transaction_id = payload["transaction_id"]

        Order = env["tool.rental.order"]
        paid_order = Order.search([("payment_transaction_id", "=", transaction_id)], limit=1)
        if paid_order:
            log_vals["order_id"] = paid_order.id
            if paid_order.name != order_ref:
                return self._respond(
                    log_vals,
                    409,
                    "conflict",
                    f"Transaction {transaction_id} was already used for order {paid_order.name}.",
                )
            return self._respond(
                log_vals,
                200,
                "duplicate",
                "Transaction already processed.",
                duplicate=True,
                order_ref=paid_order.name,
                state=paid_order.state,
            )

        order = Order.search([("name", "=", order_ref)], limit=1)
        if not order:
            return self._respond(log_vals, 404, "not_found", f"Order {order_ref} not found.")
        log_vals["order_id"] = order.id

        if payload["status"] != "success":
            return self._respond(
                log_vals,
                200,
                "ignored",
                f"Payment status is {payload['status']}.",
                processed=False,
                order_ref=order.name,
            )

        try:
            order.lock_for_update()
        except LockError:
            return self._respond(
                log_vals, 409, "conflict", f"Order {order.name} is being processed, retry later."
            )
        if order.state != "rented":
            return self._respond(
                log_vals,
                409,
                "conflict",
                f"Order {order.name} cannot be paid in state {order.state}.",
            )
        currency = order.currency_id
        amount = payload["amount"]
        if payload["currency"].upper() != currency.name or currency.compare_amounts(
            amount, order.amount_total
        ):
            return self._respond(
                log_vals,
                422,
                "amount_mismatch",
                f"Expected {order.amount_total} {currency.name}, "
                f"got {amount} {payload['currency']}.",
            )

        order._register_payment(transaction_id)
        return self._respond(
            log_vals,
            200,
            "success",
            "Payment registered.",
            order_ref=order.name,
            state=order.state,
        )

    def _parse_payload(self, body):
        try:
            payload = json.loads(body)
        except ValueError:
            return {}, "The request body is not valid JSON."
        if not isinstance(payload, dict):
            return {}, "The request body must be a JSON object."
        for key in ("order_ref", "transaction_id", "currency", "status"):
            value = payload.get(key)
            if not isinstance(value, str) or not value.strip():
                return payload, f"Field '{key}' must be a non-empty string."
            if "\x00" in value:
                return payload, f"Field '{key}' contains a NUL character."
        amount = payload.get("amount")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            return payload, "Field 'amount' must be a number."
        # json accepts NaN, Infinity and integers of any size
        try:
            finite = math.isfinite(amount) and abs(amount) < 1e15
        except OverflowError:
            finite = False
        if not finite:
            return payload, "Field 'amount' is out of range."
        return payload, None

    def _check_signature(self, secret, body, signature):
        if not signature:
            return False
        expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected.encode(), signature.strip().lower().encode())

    def _text(self, value):
        # PostgreSQL text can't hold NUL, the log row must still be written
        return value.replace("\x00", "") if isinstance(value, str) else False

    def _respond(self, log_vals, http_status, result, message, **data):
        # sudo: the public user has no access to the log, rejected requests are logged too
        request.env["tool.rental.webhook.log"].sudo().create(
            {**log_vals, "result": result, "http_status": http_status, "message": message}
        )
        _logger.info(
            "Payment webhook: transaction=%r order=%r result=%s http=%s",
            log_vals["transaction_id"],
            log_vals["order_ref"],
            result,
            http_status,
        )
        if http_status >= 400:
            data = {"status": "error", "error": result, "message": message}
        else:
            data = {"status": "ok", **data}
        return request.make_json_response(data, status=http_status)
