package shop;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.util.List;
import org.junit.jupiter.api.Test;

class CheckoutTest {
    @Test
    void testCheckoutHalfOff() {
        assertEquals("total: 3.00", Checkout.checkout(List.of(new Item(2, 3)), new HalfOff()));
    }

    @Test
    void testSubtotal() {
        assertEquals(7.0, Pricing.subtotal(List.of(new Item(2, 3), new Item(1, 1))));
    }
}
