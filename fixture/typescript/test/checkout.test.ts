import assert from "node:assert";
import { test } from "node:test";
import { checkout } from "../src/checkout.ts";
import { HalfOff } from "../src/discounts.ts";
import { orderSubtotal } from "../src/index.ts";

export function testCheckoutHalfOff(): void {
  assert.strictEqual(checkout([{ price: 2, quantity: 3 }], new HalfOff()), "total: 3.00");
}

export function testSubtotal(): void {
  assert.strictEqual(orderSubtotal([{ price: 2, quantity: 3 }, { price: 1, quantity: 1 }]), 7);
}

test("checkout half off", testCheckoutHalfOff);
test("subtotal", testSubtotal);
