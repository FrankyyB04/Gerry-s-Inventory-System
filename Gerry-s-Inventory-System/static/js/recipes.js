document.addEventListener('DOMContentLoaded', () => {
  const recipeModal = document.getElementById('editRecipeModal');
  const recipeForm = document.getElementById('editRecipeForm');
  const recipeTitleEl = document.getElementById('editRecipeDishTitle');
  const rowsContainer = document.getElementById('recipeIngredientRows');
  const addRowBtn = document.getElementById('addRecipeRowBtn');
  const rowTemplate = document.getElementById('recipeRowTemplate');

  if (!recipeModal || !recipeForm || !rowsContainer || !rowTemplate) return;

  function appendRecipeRow(selectedIngId = '', qtyVal = '') {
    const clone = rowTemplate.content.cloneNode(true);
    const rowEl = clone.querySelector('.recipe-edit-row');
    const selectEl = rowEl.querySelector('select[name="ingredient_id[]"]');
    const qtyEl = rowEl.querySelector('input[name="quantity_required[]"]');
    const removeBtn = rowEl.querySelector('.js-remove-recipe-row');

    if (selectedIngId) selectEl.value = String(selectedIngId);
    if (qtyVal) qtyEl.value = qtyVal;

    removeBtn.addEventListener('click', () => {
      if (rowsContainer.children.length > 1) {
        rowEl.remove();
      }
    });

    rowsContainer.appendChild(rowEl);
  }

  document.querySelectorAll('.js-open-edit-recipe').forEach((btn) => {
    btn.addEventListener('click', () => {
      recipeForm.action = btn.dataset.updateUrl;
      if (recipeTitleEl) recipeTitleEl.textContent = btn.dataset.dishName;
      rowsContainer.innerHTML = '';

      let lines = [];
      try {
        lines = JSON.parse(btn.dataset.recipeJson || '[]');
      } catch (e) {
        lines = [];
      }

      if (lines.length === 0) {
        appendRecipeRow();
      } else {
        lines.forEach((line) => appendRecipeRow(line.ingredient_id, line.quantity));
      }

      recipeModal.classList.add('is-open');
    });
  });

  if (addRowBtn) {
    addRowBtn.addEventListener('click', () => appendRecipeRow());
  }
});
