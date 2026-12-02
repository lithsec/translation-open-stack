export function tail(text: string, max: number): string {
  const t = text.trim();
  if (t.length <= max) return t;
  const cut = t.slice(t.length - max);
  const sp = cut.indexOf(" ");
  return (sp > 0 && sp < cut.length - 1 ? cut.slice(sp + 1) : cut).trim();
}

