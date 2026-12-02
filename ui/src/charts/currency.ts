// The currency every amount is shown in (the app's home currency). Set once from the API status;
// charts and text formatters read it at call time.

type Formats = { whole: Intl.NumberFormat; exact: Intl.NumberFormat; compact: Intl.NumberFormat; code: string; symbol: string };

function build(code: string): Formats {
  const whole = new Intl.NumberFormat("en-GB", { style: "currency", currency: code, maximumFractionDigits: 0 });
  const symbol = whole.formatToParts(0).find((p) => p.type === "currency")?.value ?? code;
  return {
    code,
    symbol,
    whole,
    exact: new Intl.NumberFormat("en-GB", { style: "currency", currency: code, minimumFractionDigits: 2 }),
    compact: new Intl.NumberFormat("en-GB", { style: "currency", currency: code, notation: "compact", maximumFractionDigits: 1 }),
  };
}

let current = build("GBP");
const cache = new Map<string, Formats>([["GBP", current]]);

export function formats(code?: string): Formats {
  if (!code || code === current.code) return current;
  let f = cache.get(code);
  if (!f) {
    try {
      f = build(code);
    } catch {
      f = current;
    }
    cache.set(code, f);
  }
  return f;
}

/** Returns true when it changed (so the caller can re-render). */
export function setCurrency(code: string): boolean {
  if (!code || code === current.code) return false;
  current = formats(code);
  return true;
}
