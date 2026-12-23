package shop;

import static shop.Util.clamp;

public class HalfOff extends Discount {
    @Override
    public double apply(double total) {
        return clamp(total / 2);
    }
}
