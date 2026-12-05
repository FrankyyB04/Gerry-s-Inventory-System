document.addEventListener('DOMContentLoaded', () => {
  const notifBtn = document.getElementById('notifBellBtn');
  const notifPopover = document.getElementById('notifPopover');
  if (!notifBtn || !notifPopover) return;

  notifBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    notifPopover.classList.toggle('is-open');
  });

  document.addEventListener('click', (e) => {
    if (!notifPopover.contains(e.target) && e.target !== notifBtn) {
      notifPopover.classList.remove('is-open');
    }
  });
});
