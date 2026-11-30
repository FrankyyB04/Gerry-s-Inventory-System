/* The Content-Security-Policy blocks inline style attributes, so bar widths are
   declared with data-bar-pct and applied here through the CSSOM. */
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('[data-bar-pct]').forEach((bar) => {
    const raw = parseFloat(bar.dataset.barPct);
    const pct = Number.isFinite(raw) ? Math.max(0, Math.min(100, raw)) : 0;
    bar.style.width = `${pct}%`;
  });
});
