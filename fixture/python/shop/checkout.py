from . import order_subtotal
from .discounts import Discount
from .util import clamp as limit
from .util import logged


@logged
def format_receipt(total):
    return f"total: {total:.2f}"


def checkout(items, discount: Discount):
    total = order_subtotal(items)
    total = discount.apply(total)
    return format_receipt(limit(total))
