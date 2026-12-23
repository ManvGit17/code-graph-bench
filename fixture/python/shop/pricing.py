def line_total(item):
    price, quantity = item
    return price * quantity


def subtotal(items):
    return sum(line_total(item) for item in items)
