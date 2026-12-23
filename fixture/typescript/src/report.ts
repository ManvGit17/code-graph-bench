// Same method name as Discount.apply, but unrelated and never called.
export class Report {
  apply(total: number): string {
    return String(total);
  }
}
