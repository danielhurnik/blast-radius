export function cls(...names: (string | false | null | undefined)[]) {
  return names.filter(Boolean).join(" ");
}

export function fmtAmt(n: number) {
  return (n / 100).toFixed(2);
}

export function shortId(id: string) {
  return id.slice(-6);
}

export function debounce<A extends unknown[]>(fn: (...args: A) => void, ms: number) {
  let timer: number | undefined;
  return (...args: A) => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => fn(...args), ms);
  };
}
