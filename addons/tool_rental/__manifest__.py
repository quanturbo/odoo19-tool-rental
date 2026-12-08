{
    "name": "Tool Rental",
    "version": "19.0.1.0.0",
    "category": "Services",
    "summary": "Rent tools to customers: handover, return and payment tracking",
    "author": "quanturbo",
    "license": "LGPL-3",
    "depends": ["base", "contacts", "mail"],
    "data": [
        "security/tool_rental_security.xml",
        "security/ir.model.access.csv",
        "data/ir_sequence_data.xml",
        "views/tool_rental_item_views.xml",
        "views/tool_rental_order_views.xml",
        "views/res_partner_views.xml",
        "views/tool_rental_menus.xml",
    ],
    "application": True,
}
