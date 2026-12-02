// Colour by meaning, the same everywhere: each group has one fixed palette slot (see the backend's
// categories.GROUPS), so filtering never repaints a group. Values are CSS variables: SVG
// attributes don't take var(), so marks set them through `style`.

export const GROUP_SLOT: Record<string, number | null> = {
  Bills: 0,
  Everyday: 1,
  Lifestyle: 2,
  Travel: 3,
  Finance: 4,
  Income: 5,
  Savings: 6,
  Transfers: null,
  Other: null,
};
export const SPEND_GROUPS = ["Bills", "Everyday", "Lifestyle", "Travel", "Finance", "Other"];

export const slot = (i: number) => `var(--fin-p${i % 8})`;
export const groupColor = (g: string | null | undefined) => {
  const s = g ? GROUP_SLOT[g] : null;
  return s == null ? "var(--fin-neutral)" : slot(s);
};
export const ACCENT = "var(--fin-accent)";
export const MUTED = "var(--fin-muted-mark)";
export const DANGER = "var(--fin-danger)";
export const WARNING = "var(--fin-warning)";
export const POSITIVE = "var(--fin-positive)";
