package shop;

// Same method name as Discount.apply, but unrelated and never called.
public class Report {
    public String apply(double total) {
        return String.valueOf(total);
    }
}
