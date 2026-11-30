document.addEventListener('DOMContentLoaded', () => {
  const container = document.getElementById('dishCalculatorRoot');
  if (!container) return;

  const apiUrl = container.dataset.apiUrl;
  const csrfToken = document.querySelector('[name=csrfmiddlewaretoken]')?.value || '';

  const totalCostEl = document.getElementById('calcTotalCost');
  const totalOrdersEl = document.getElementById('calcTotalOrders');
  const reqBodyEl = document.getElementById('calcRequirementsBody');
  const openDeductBtn = document.getElementById('openDeductModalBtn');
  const clearOrdersBtn = document.getElementById('clearAllOrdersBtn');
  const confirmDeductModal = document.getElementById('confirmDeductModal');
  const confirmSummaryList = document.getElementById('confirmDeductSummary');

  function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
  }

  async function syncOrderQuantity(payload) {
    try {
      const resp = await fetch(apiUrl, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrfToken,
          'X-Requested-With': 'XMLHttpRequest',
        },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (!data.ok) return;

      if (totalCostEl) totalCostEl.textContent = `₱${data.total_ingredient_cost}`;
      if (totalOrdersEl) totalOrdersEl.textContent = `${data.total_dish_orders} order${data.total_dish_orders === 1 ? '' : 's'}`;

      if (openDeductBtn) {
        openDeductBtn.disabled = !(data.has_orders && data.all_sufficient);
      }

      if (reqBodyEl) {
        if (!data.requirements || data.requirements.length === 0) {
          reqBodyEl.innerHTML = `
            <tr>
              <td colspan="5" style="text-align:center; padding: 28px; color: var(--text-secondary);">
                Select one or more dishes on the left to calculate required raw ingredients and estimated peso costs.
              </td>
            </tr>`;
        } else {
          reqBodyEl.innerHTML = data.requirements.map((r) => `
            <tr>
              <td>
                <span class="item-primary-name">${escapeHtml(r.name)}</span>
                <span class="item-sub-code">On hand: ${escapeHtml(r.on_hand_display)} ${escapeHtml(r.unit)}</span>
              </td>
              <td><strong>${escapeHtml(r.quantity_needed_display)} ${escapeHtml(r.unit)}</strong></td>
              <td>₱${escapeHtml(r.avg_price)}</td>
              <td><strong>₱${escapeHtml(r.line_cost)}</strong></td>
              <td>
                ${r.is_sufficient
                  ? '<span class="status-pill status-pill-positive">Enough stock</span>'
                  : '<span class="status-pill status-pill-critical">Insufficient</span>'}
              </td>
            </tr>
          `).join('');
        }
      }

      if (confirmSummaryList) {
        confirmSummaryList.innerHTML = (data.selected_dishes || []).map((d) =>
          `<li><strong>${d.orders}×</strong> ${escapeHtml(d.name)}</li>`
        ).join('');
      }
    } catch (err) {
      console.error('Calculator sync error:', err);
    }
  }

  document.querySelectorAll('.dish-order-row').forEach((row) => {
    const dishId = row.dataset.dishId;
    const input = row.querySelector('.qty-step-input');
    const minusBtn = row.querySelector('.js-qty-minus');
    const plusBtn = row.querySelector('.js-qty-plus');

    function applyQty(newQty) {
      const clamped = Math.max(0, Math.min(999, parseInt(newQty || '0', 10) || 0));
      input.value = clamped;
      row.classList.toggle('is-selected', clamped > 0);
      syncOrderQuantity({ action: 'set', dish_id: dishId, quantity: clamped });
    }

    if (minusBtn) minusBtn.addEventListener('click', () => applyQty((parseInt(input.value, 10) || 0) - 1));
    if (plusBtn) plusBtn.addEventListener('click', () => applyQty((parseInt(input.value, 10) || 0) + 1));
    if (input) input.addEventListener('change', () => applyQty(input.value));
  });

  if (clearOrdersBtn) {
    clearOrdersBtn.addEventListener('click', () => {
      document.querySelectorAll('.dish-order-row').forEach((row) => {
        row.classList.remove('is-selected');
        const inp = row.querySelector('.qty-step-input');
        if (inp) inp.value = 0;
      });
      syncOrderQuantity({ action: 'clear' });
    });
  }

  if (openDeductBtn && confirmDeductModal) {
    openDeductBtn.addEventListener('click', () => {
      if (!openDeductBtn.disabled) {
        confirmDeductModal.classList.add('is-open');
      }
    });
  }

  // Reversal confirmation modal triggers
  const reverseModal = document.getElementById('confirmReverseModal');
  const reverseForm = document.getElementById('reverseTxnForm');
  const reverseRefLabel = document.getElementById('reverseTxnRefLabel');
  document.querySelectorAll('.js-open-reverse-modal').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (!reverseModal || !reverseForm) return;
      reverseForm.action = btn.dataset.reverseUrl;
      if (reverseRefLabel) reverseRefLabel.textContent = btn.dataset.refCode;
      reverseModal.classList.add('is-open');
    });
  });
});
