import { Discount } from "./discounts.ts";
import { orderSubtotal } from "./index.ts";
import type { Item } from "./pricing.ts";
import { clamp as limit } from "./util.ts";

export function formatReceipt(total: number): string {
  return `total: ${total.toFixed(2)}`;
}

export function checkout(items: Item[], discount: Discount): string {
  let total = orderSubtotal(items);
  total = discount.apply(total);
  return formatReceipt(limit(total));
}
