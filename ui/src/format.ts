// Money and dates, one style everywhere. Amounts arrive in hundredths (pence) of the home currency;
// the names say gbp for history, but they follow the home currency (charts/currency.ts).
import { formats } from "./charts/currency";

export { setCurrency } from "./charts/currency";
const MONTH = new Intl.DateTimeFormat("en-GB", { month: "short", year: "numeric" });
const MONTH_SHORT = new Intl.DateTimeFormat("en-GB", { month: "short" });
const MONTH_LONG = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric" });
const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });
const DAY_YEAR = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });

const sign = (p: number, s: string) => (p < 0 ? "−" + s : s);

/** £1,234 (whole pounds) */
export const gbp = (p: number | null | undefined) => (p == null ? "–" : sign(p, formats().whole.format(Math.abs(p) / 100)));
/** £1,234.56 */
export const gbpx = (p: number | null | undefined) => (p == null ? "–" : sign(p, formats().exact.format(Math.abs(p) / 100)));
/** An amount in a given currency (an account's own), exact: NZ$12.30 */
export const money = (p: number | null | undefined, currency: string) =>
  p == null ? "–" : sign(p, formats(currency).exact.format(Math.abs(p) / 100));
/** The home currency's symbol, for input labels. */
export const sym = () => formats().symbol;
/** +£12 / −£12 */
export const gbpSigned = (p: number) => (p > 0 ? "+" : p < 0 ? "−" : "") + formats().whole.format(Math.abs(p) / 100);
/** pence -> pounds for chart axes (charts work in pounds so axis ticks are round) */
export const pounds = (p: number) => p / 100;

const asDate = (s: string) => new Date((s.length === 7 ? s + "-01" : s) + "T00:00:00");
export const monthLabel = (m: string) => MONTH.format(asDate(m));
export const monthShort = (m: string) => {
  const d = asDate(m);
  return d.getMonth() === 0 ? `${MONTH_SHORT.format(d)} ${String(d.getFullYear()).slice(2)}` : MONTH_SHORT.format(d);
};
export const monthLong = (m: string) => MONTH_LONG.format(asDate(m));
export const day = (s: string) => DAY.format(asDate(s));
export const dayYear = (s: string) => DAY_YEAR.format(asDate(s));
export const pct = (v: number | null | undefined, digits = 0) => (v == null ? "–" : `${v.toFixed(digits)}%`);

export function change(now: number, before: number): number | null {
  return before ? ((now - before) / Math.abs(before)) * 100 : null;
}

export const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

export function addMonths(m: string, n: number): string {
  const d = asDate(m);
  d.setDate(1);
  d.setMonth(d.getMonth() + n);
  return iso(d).slice(0, 7);
}

export function monthEnd(m: string): string {
  const d = asDate(m);
  return iso(new Date(d.getFullYear(), d.getMonth() + 1, 0));
}

/** "£12.30" / "12.30" / "12" -> 1230 pence; null if it isn't a number. */
export function parsePounds(s: string): number | null {
  const t = s.replace(/[^\d.-]/g, "");
  if (!t) return null;
  if (!/^-?\d+(\.\d{1,2})?$/.test(t)) return null;
  return Math.round(parseFloat(t) * 100);
}

export function relDays(n: number): string {
  if (n <= 0) return "today";
  if (n === 1) return "yesterday";
  if (n < 45) return `${n} days ago`;
  return `${Math.round(n / 30)} months ago`;
}
