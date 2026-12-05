/* Undo / Reverse confirmation modal.
   Lives outside calculator.js so the Transactions & audit page can use it even
   though that page has no dish order calculator. */
document.addEventListener('DOMContentLoaded', () => {
  const reverseModal = document.getElementById('confirmReverseModal');
  const reverseForm = document.getElementById('reverseTxnForm');
  const reverseRefLabel = document.getElementById('reverseTxnRefLabel');

  if (!reverseModal || !reverseForm) return;

  document.querySelectorAll('.js-open-reverse-modal').forEach((btn) => {
    btn.addEventListener('click', () => {
      reverseForm.action = btn.dataset.reverseUrl || '';
      if (reverseRefLabel) reverseRefLabel.textContent = btn.dataset.refCode || '';
      reverseModal.classList.add('is-open');
      const reasonInput = reverseForm.querySelector('input[name="reversal_reason"]');
      if (reasonInput) {
        reasonInput.value = '';
        reasonInput.focus();
      }
    });
  });
});
