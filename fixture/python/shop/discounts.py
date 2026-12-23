from .util import clamp


class Discount:
    def apply(self, total):
        return total


class HalfOff(Discount):
    def apply(self, total):
        return clamp(total / 2)
