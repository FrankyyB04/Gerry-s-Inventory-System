/* Top-right account menu + profile picture cropper.
   Cropping and zooming happen in the browser for a live preview only: the
   server sniffs, limits, re-crops and re-encodes whatever it receives
   (accounts/forms.py and accounts/views.py). */
document.addEventListener('DOMContentLoaded', () => {
  const menuBtn = document.getElementById('accountMenuBtn');
  const menu = document.getElementById('accountMenuPopover');

  if (menuBtn && menu) {
    const closeMenu = () => {
      menu.classList.remove('is-open');
      menuBtn.setAttribute('aria-expanded', 'false');
    };

    menuBtn.addEventListener('click', (event) => {
      event.stopPropagation();
      const isOpen = menu.classList.toggle('is-open');
      menuBtn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    });

    document.addEventListener('click', (event) => {
      if (menu.classList.contains('is-open')
        && !menu.contains(event.target)
        && !menuBtn.contains(event.target)) {
        closeMenu();
      }
    });

    menu.addEventListener('click', (event) => {
      if (event.target.closest('.account-menu-item')) closeMenu();
    });

    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') closeMenu();
    });
  }

  const modal = document.getElementById('avatarModal');
  const form = document.getElementById('avatarUploadForm');
  if (!modal || !form) return;

  const openBtn = document.getElementById('openAvatarModalBtn');
  const pickBtn = document.getElementById('avatarPickBtn');
  const fileInput = document.getElementById('avatarFileInput');
  const dropzone = document.getElementById('avatarDropzone');
  const stage = document.getElementById('avatarStage');
  const frame = document.getElementById('avatarCropFrame');
  const canvas = document.getElementById('avatarCropCanvas');
  const zoomInput = document.getElementById('avatarZoom');
  const zoomValue = document.getElementById('avatarZoomValue');
  const saveBtn = document.getElementById('avatarSaveBtn');
  const errorBox = document.getElementById('avatarModalError');

  if (!canvas || !frame) return;

  const VIEW = canvas.width;              // square viewport, in canvas pixels
  const OUTPUT = 512;                     // saved picture size
  const MAX_BYTES = 8 * 1024 * 1024;      // local file limit before cropping
  const ALLOWED_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
  const context = canvas.getContext('2d');

  let photo = null;
  let zoom = 1;
  let offsetX = 0;
  let offsetY = 0;
  let drag = null;

  function showError(message) {
    errorBox.textContent = message;
    errorBox.classList.add('is-visible');
  }

  function clearError() {
    errorBox.textContent = '';
    errorBox.classList.remove('is-visible');
  }

  function coverSize() {
    const cover = Math.max(VIEW / photo.naturalWidth, VIEW / photo.naturalHeight);
    return {
      width: photo.naturalWidth * cover * zoom,
      height: photo.naturalHeight * cover * zoom,
    };
  }

  function clampOffsets() {
    if (!photo) return;
    const size = coverSize();
    const limitX = Math.max(0, (size.width - VIEW) / 2);
    const limitY = Math.max(0, (size.height - VIEW) / 2);
    offsetX = Math.min(limitX, Math.max(-limitX, offsetX));
    offsetY = Math.min(limitY, Math.max(-limitY, offsetY));
  }

  function draw() {
    context.clearRect(0, 0, VIEW, VIEW);
    if (!photo) return;
    const size = coverSize();
    context.drawImage(
      photo,
      (VIEW - size.width) / 2 + offsetX,
      (VIEW - size.height) / 2 + offsetY,
      size.width,
      size.height
    );
  }

  function resetCrop() {
    zoom = 1;
    offsetX = 0;
    offsetY = 0;
    zoomInput.value = '1';
    zoomValue.textContent = '100%';
    clampOffsets();
    draw();
  }

  function loadFile(file) {
    clearError();
    if (!file) return;
    if (!ALLOWED_TYPES.includes(file.type)) {
      showError('Choose a JPG, PNG or WebP image.');
      return;
    }
    if (file.size > MAX_BYTES) {
      showError('That image is larger than 8 MB. Choose a smaller file.');
      return;
    }

    const reader = new FileReader();
    reader.onload = () => {
      const image = new Image();
      image.onload = () => {
        photo = image;
        dropzone.classList.add('is-hidden');
        stage.classList.add('is-visible');
        saveBtn.disabled = false;
        resetCrop();
        frame.focus();
      };
      image.onerror = () => showError('That file could not be read as an image.');
      image.src = reader.result;
    };
    reader.onerror = () => showError('That file could not be read.');
    reader.readAsDataURL(file);
  }

  if (openBtn) {
    openBtn.addEventListener('click', () => {
      clearError();
      modal.classList.add('is-open');
      if (photo) {
        saveBtn.focus();
      } else {
        pickBtn.focus();
      }
    });
  }

  if (pickBtn) pickBtn.addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', () => loadFile(fileInput.files && fileInput.files[0]));

  ['dragenter', 'dragover'].forEach((type) => {
    dropzone.addEventListener(type, (event) => {
      event.preventDefault();
      dropzone.classList.add('is-dragover');
    });
  });

  ['dragleave', 'drop'].forEach((type) => {
    dropzone.addEventListener(type, (event) => {
      event.preventDefault();
      dropzone.classList.remove('is-dragover');
    });
  });

  dropzone.addEventListener('drop', (event) => {
    if (event.dataTransfer && event.dataTransfer.files.length) {
      loadFile(event.dataTransfer.files[0]);
    }
  });

  zoomInput.addEventListener('input', () => {
    zoom = Number(zoomInput.value) || 1;
    zoomValue.textContent = `${Math.round(zoom * 100)}%`;
    clampOffsets();
    draw();
  });

  frame.addEventListener('pointerdown', (event) => {
    if (!photo) return;
    drag = { x: event.clientX, y: event.clientY, startX: offsetX, startY: offsetY };
    frame.setPointerCapture(event.pointerId);
    event.preventDefault();
  });

  frame.addEventListener('pointermove', (event) => {
    if (!drag || !photo) return;
    const ratio = VIEW / frame.clientWidth;  // canvas pixels per CSS pixel
    offsetX = drag.startX + (event.clientX - drag.x) * ratio;
    offsetY = drag.startY + (event.clientY - drag.y) * ratio;
    clampOffsets();
    draw();
  });

  ['pointerup', 'pointercancel'].forEach((type) => {
    frame.addEventListener(type, () => {
      drag = null;
    });
  });

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    if (!photo) return;
    clearError();

    saveBtn.disabled = true;
    saveBtn.textContent = 'Saving…';

    const restoreButton = () => {
      saveBtn.disabled = false;
      saveBtn.textContent = 'Save photo';
    };

    const output = document.createElement('canvas');
    output.width = OUTPUT;
    output.height = OUTPUT;
    const outputContext = output.getContext('2d');
    outputContext.fillStyle = '#FFFFFF';
    outputContext.fillRect(0, 0, OUTPUT, OUTPUT);
    const size = coverSize();
    const ratio = OUTPUT / VIEW;
    outputContext.drawImage(
      photo,
      ((VIEW - size.width) / 2 + offsetX) * ratio,
      ((VIEW - size.height) / 2 + offsetY) * ratio,
      size.width * ratio,
      size.height * ratio
    );

    output.toBlob(async (blob) => {
      if (!blob) {
        showError('Could not prepare that image. Try a different file.');
        restoreButton();
        return;
      }

      const payload = new FormData(form);
      payload.set('avatar', blob, 'avatar.jpg');

      try {
        const response = await fetch(form.action, {
          method: 'POST',
          body: payload,
          headers: { 'X-Requested-With': 'XMLHttpRequest', Accept: 'application/json' },
          credentials: 'same-origin',
        });
        const data = await response.json().catch(() => null);
        if (response.ok && data && data.ok) {
          window.location.reload();
          return;
        }
        showError((data && data.error) || 'Could not save the photo. Please try again.');
      } catch (error) {
        showError('Could not reach the server. Check your connection and try again.');
      }
      restoreButton();
    }, 'image/jpeg', 0.92);
  });
});
