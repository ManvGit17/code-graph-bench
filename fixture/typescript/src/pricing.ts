export type Item = { price: number; quantity: number };

export function lineTotal(item: Item): number {
  return item.price * item.quantity;
}

export function subtotal(items: Item[]): number {
  let total = 0;
  for (const item of items) total += lineTotal(item);
  return total;
}
