/* Success confirmation pop-ups. Success and info toasts fade out automatically;
   error and warning toasts stay until dismissed so nothing important is missed. */
document.addEventListener('DOMContentLoaded', () => {
  const AUTO_DISMISS_MS = 5000;

  function removeToast(toast) {
    toast.classList.add('is-leaving');
    window.setTimeout(() => toast.remove(), 220);
  }

  document.querySelectorAll('[data-toast]').forEach((toast) => {
    const closeBtn = toast.querySelector('[data-dismiss-toast]');
    if (closeBtn) {
      closeBtn.addEventListener('click', () => removeToast(toast));
    }
    if (toast.classList.contains('toast-success') || toast.classList.contains('toast-info')) {
      window.setTimeout(() => removeToast(toast), AUTO_DISMISS_MS);
    }
  });
});
