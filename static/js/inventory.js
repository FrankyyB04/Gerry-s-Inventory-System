document.addEventListener('DOMContentLoaded', () => {
  const openAddBtn = document.getElementById('openAddItemModalBtn');
  const addModal = document.getElementById('addItemModal');
  if (openAddBtn && addModal) {
    openAddBtn.addEventListener('click', () => addModal.classList.add('is-open'));
  }

  const editModal = document.getElementById('editItemModal');
  const editForm = document.getElementById('editItemForm');
  document.querySelectorAll('.js-open-edit-item').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (!editModal || !editForm) return;
      editForm.action = btn.dataset.editUrl;
      editForm.querySelector('[name="item_code"]').value = btn.dataset.code;
      editForm.querySelector('[name="name"]').value = btn.dataset.name;
      editForm.querySelector('[name="department"]').value = btn.dataset.deptId;
      editForm.querySelector('[name="unit"]').value = btn.dataset.unit;
      editForm.querySelector('[name="stock_on_hand"]').value = btn.dataset.stock;
      editForm.querySelector('[name="minimum_par"]').value = btn.dataset.par;
      editForm.querySelector('[name="average_price"]').value = btn.dataset.price;
      editModal.classList.add('is-open');
    });
  });

  const deleteModal = document.getElementById('deleteItemModal');
  const deleteForm = document.getElementById('deleteItemForm');
  const deleteNameEl = document.getElementById('deleteItemNameLabel');
  document.querySelectorAll('.js-open-delete-item').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (!deleteModal || !deleteForm) return;
      deleteForm.action = btn.dataset.deleteUrl;
      if (deleteNameEl) deleteNameEl.textContent = `${btn.dataset.name} (${btn.dataset.code})`;
      deleteModal.classList.add('is-open');
    });
  });
});
