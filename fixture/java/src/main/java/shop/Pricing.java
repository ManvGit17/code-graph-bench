package shop;

import java.util.List;

public final class Pricing {
    public static double lineTotal(Item item) {
        return item.price() * item.quantity();
    }

    public static double subtotal(List<Item> items) {
        double total = 0;
        for (Item item : items) {
            total += lineTotal(item);
        }
        return total;
    }
}
