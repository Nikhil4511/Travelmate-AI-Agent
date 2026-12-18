"""Where the payment provider sends the browser after a TEST payment. It shows a message only: the real status is
checked by the signed-in app (and the provider's webhook), never from this page's address."""

from __future__ import annotations

from components import ui

ui.page_title("Payment step finished", "You can close this tab.")
ui.notice("info", "Test payment (no real money)",
          "If you just paid on the provider's page, go back to your TravelMate tab, open Book, and press "
          "\"Check payment status\". The status shown there comes from the payment provider, not from this page.")
