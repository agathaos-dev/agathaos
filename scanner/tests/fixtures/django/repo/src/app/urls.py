"""Routes to each domain's entry points."""

from src.app.catalog.views import list_products
from src.app.commerce.services.checkout import checkout

ROUTES = [("catalog/", list_products), ("checkout/", checkout)]
