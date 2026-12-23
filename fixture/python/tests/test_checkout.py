import unittest

from shop import order_subtotal
from shop.checkout import checkout
from shop.discounts import HalfOff


class CheckoutTest(unittest.TestCase):
    def test_checkout_half_off(self):
        self.assertEqual(checkout([(2.0, 3)], HalfOff()), "total: 3.00")

    def test_subtotal(self):
        self.assertEqual(order_subtotal([(2.0, 3), (1.0, 1)]), 7.0)


if __name__ == "__main__":
    unittest.main()
