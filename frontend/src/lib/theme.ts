/** Keep the `dark` class on <html> in sync with the OS setting (index.html sets it before first paint). */
export function followSystemTheme() {
  const mql = window.matchMedia("(prefers-color-scheme: dark)")
  const apply = () => document.documentElement.classList.toggle("dark", mql.matches)
  apply()
  mql.addEventListener("change", apply)
}
