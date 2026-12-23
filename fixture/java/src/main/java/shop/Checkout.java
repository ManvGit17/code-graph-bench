package shop;

import java.util.List;
import java.util.Locale;

public final class Checkout {
    public static String formatReceipt(double total) {
        return String.format(Locale.ROOT, "total: %.2f", total);
    }

    public static String checkout(List<Item> items, Discount discount) {
        double total = Pricing.subtotal(items);
        total = discount.apply(total);
        return formatReceipt(Util.clamp(total));
    }
}
