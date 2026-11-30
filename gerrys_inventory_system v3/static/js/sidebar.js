document.addEventListener('DOMContentLoaded', () => {
  const STORAGE_KEY = 'gg_lucena_sidebar_collapsed';
  const collapseBtn = document.getElementById('sidebarCollapseBtn');
  const mobileBtn = document.getElementById('mobileMenuBtn');

  if (localStorage.getItem(STORAGE_KEY) === '1' && window.innerWidth > 820) {
    document.body.classList.add('sidebar-collapsed');
  }

  if (collapseBtn) {
    collapseBtn.addEventListener('click', () => {
      document.body.classList.toggle('sidebar-collapsed');
      const isCollapsed = document.body.classList.contains('sidebar-collapsed');
      localStorage.setItem(STORAGE_KEY, isCollapsed ? '1' : '0');
    });
  }

  if (mobileBtn) {
    mobileBtn.addEventListener('click', () => {
      document.body.classList.toggle('sidebar-mobile-open');
    });
  }

  // Password visibility toggle on Login screen
  const pwdToggle = document.getElementById('togglePasswordBtn');
  const pwdInput = document.getElementById('id_password');
  if (pwdToggle && pwdInput) {
    pwdToggle.addEventListener('click', () => {
      const isHidden = pwdInput.type === 'password';
      pwdInput.type = isHidden ? 'text' : 'password';
      pwdToggle.textContent = isHidden ? 'Hide' : 'Show';
    });
  }

  // Provisioned account help modal on Login screen
  const helpBtn = document.getElementById('forgotPwdHelpBtn');
  const helpModal = document.getElementById('provisioningHelpModal');
  if (helpBtn && helpModal) {
    helpBtn.addEventListener('click', () => helpModal.classList.add('is-open'));
  }

  // Generic modal close handlers
  document.querySelectorAll('[data-close-modal]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const targetId = btn.getAttribute('data-close-modal');
      const modal = document.getElementById(targetId);
      if (modal) modal.classList.remove('is-open');
    });
  });

  document.querySelectorAll('.modal-backdrop').forEach((backdrop) => {
    backdrop.addEventListener('click', (e) => {
      if (e.target === backdrop) {
        backdrop.classList.remove('is-open');
      }
    });
  });
});
