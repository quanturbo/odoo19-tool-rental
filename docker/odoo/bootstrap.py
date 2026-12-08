import os

params = env["ir.config_parameter"]
# wkhtmltopdf can't reach web.base.url from inside the container
params.set_param("report.url", "http://nginx")

webhook_secret = os.environ.get("TOOL_RENTAL_WEBHOOK_SECRET")
if webhook_secret:
    params.set_param("tool_rental.webhook_secret", webhook_secret)

uah = env["res.currency"].with_context(active_test=False).search([("name", "=", "UAH")])
uah.active = True
env.ref("base.main_company").currency_id = uah

env["res.lang"]._activate_lang("uk_UA")
env.ref("base.user_admin").lang = "uk_UA"

# committed together with the settings above, the entrypoint runs this script until it is set
params.set_param("tool_rental.bootstrap_done", "1")
env.cr.commit()
