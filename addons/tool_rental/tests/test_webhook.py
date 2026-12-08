import hashlib
import hmac
import json

from odoo.tests import HttpCase, tagged

from .common import ToolRentalCommon

WEBHOOK_URL = "/tool_rental/webhook/payment"
SECRET = "test-webhook-secret"


@tagged("post_install", "-at_install")
class TestPaymentWebhook(ToolRentalCommon, HttpCase):
    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("tool_rental.webhook_secret", SECRET)
        self.order = self._create_order(self.drill | self.saw, days=3)
        self.order.action_rent()
        self.Log = self.env["tool.rental.webhook.log"]

    def _payload(self, **values):
        return {
            "order_ref": self.order.name,
            "amount": 1050.0,
            "currency": self.order.currency_id.name,
            "status": "success",
            "transaction_id": "tx_8f3a21",
            **values,
        }

    def _sign(self, body, secret=SECRET):
        return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    def _post(self, payload, signature=None, body=None):
        if body is None:
            body = json.dumps(payload).encode()
        if signature is None:
            signature = self._sign(body)
        headers = {"Content-Type": "application/json"}
        if signature:
            headers["X-Signature"] = signature
        log_count = self.Log.search_count([])
        response = self.url_open(WEBHOOK_URL, data=body, headers=headers)
        self.env.invalidate_all()
        self.assertEqual(self.Log.search_count([]), log_count + 1, "each request is logged once")
        return response, self.Log.search([], limit=1)

    def _payment_messages(self, transaction_id="tx_8f3a21"):
        return self.order.message_ids.filtered(
            lambda message: transaction_id in (message.body or "")
        )

    def _assert_unpaid(self):
        self.assertEqual(self.order.state, "rented")
        self.assertFalse(self.order.payment_transaction_id)
        self.assertFalse(self.order.payment_date)

    def test_valid_signature(self):
        response, log = self._post(self._payload())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"status": "ok", "order_ref": self.order.name, "state": "paid"}
        )
        self.assertEqual(self.order.state, "paid")
        self.assertEqual(self.order.payment_transaction_id, "tx_8f3a21")
        self.assertTrue(self.order.payment_date)
        message = self._payment_messages()
        self.assertEqual(len(message), 1)
        self.assertEqual(message.author_id, self.env.ref("base.partner_root"))
        self.assertRecordValues(
            log,
            [
                {
                    "transaction_id": "tx_8f3a21",
                    "order_ref": self.order.name,
                    "order_id": self.order.id,
                    "result": "success",
                    "http_status": 200,
                }
            ],
        )

    def test_invalid_signature(self):
        body = json.dumps(self._payload()).encode()
        response, log = self._post(None, signature=self._sign(body, "wrong-secret"), body=body)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"], "invalid_signature")
        self._assert_unpaid()
        self.assertFalse(self._payment_messages())
        self.assertRecordValues(
            log,
            [{"transaction_id": "tx_8f3a21", "result": "invalid_signature", "http_status": 401}],
        )

    def test_missing_signature(self):
        response, log = self._post(self._payload(), signature="")
        self.assertEqual(response.status_code, 401)
        self._assert_unpaid()
        self.assertEqual(log.result, "invalid_signature")

    def test_unknown_order(self):
        response, log = self._post(self._payload(order_ref="RENT/1999/9999"))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"], "not_found")
        self.assertEqual(log.result, "not_found")
        self._assert_unpaid()

    def test_amount_mismatch(self):
        response, log = self._post(self._payload(amount=1049.0))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"], "amount_mismatch")
        self.assertRecordValues(log, [{"result": "amount_mismatch", "order_id": self.order.id}])
        self._assert_unpaid()

        other_currency = "EUR" if self.order.currency_id.name != "EUR" else "USD"
        response, _log = self._post(self._payload(currency=other_currency))
        self.assertEqual(response.status_code, 422)
        self._assert_unpaid()

    def test_repeated_delivery(self):
        payload = self._payload()
        first, _log = self._post(payload)
        payment_date = self.order.payment_date
        second, log = self._post(payload)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            second.json(),
            {"status": "ok", "duplicate": True, "order_ref": self.order.name, "state": "paid"},
        )
        self.assertEqual(log.result, "duplicate")
        self.assertEqual(self.order.payment_date, payment_date)
        self.assertEqual(len(self._payment_messages()), 1)

    def test_payment_in_wrong_state(self):
        self._post(self._payload())
        response, _log = self._post(self._payload(transaction_id="tx_second"))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.order.payment_transaction_id, "tx_8f3a21")

        draft = self._create_order(self.mixer, days=1)
        response, _log = self._post(
            self._payload(order_ref=draft.name, amount=400.0, transaction_id="tx_draft")
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(draft.state, "draft")

    def test_failed_payment_status(self):
        response, log = self._post(self._payload(status="failed"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["processed"], False)
        self.assertEqual(log.result, "ignored")
        self._assert_unpaid()
        self.assertFalse(self._payment_messages())

    def test_bad_request(self):
        for payload in (
            self._payload(amount="1050"),
            {key: value for key, value in self._payload().items() if key != "transaction_id"},
            self._payload(amount=float("nan")),
            self._payload(amount=float("inf")),
            self._payload(amount=10**400),
            self._payload(transaction_id="tx\x00nul"),
        ):
            response, log = self._post(payload)
            self.assertEqual(response.status_code, 400, payload)
            self.assertEqual(log.result, "bad_request")
        response, log = self._post(None, body=b"{not json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(log.result, "bad_request")
        self._assert_unpaid()
