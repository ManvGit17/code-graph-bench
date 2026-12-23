import { clamp } from "./util.ts";

export class Discount {
  apply(total: number): number {
    return total;
  }
}

export class HalfOff extends Discount {
  override apply(total: number): number {
    return clamp(total / 2);
  }
}
