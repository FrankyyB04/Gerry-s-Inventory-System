/* Runs synchronously at the start of <body> so the remembered sidebar state is
   applied before the browser paints, avoiding the collapse animation on load. */
(function () {
  try {
    if (localStorage.getItem('gg_lucena_sidebar_collapsed') === '1' && window.innerWidth > 820) {
      document.body.classList.add('sidebar-collapsed');
    }
  } catch (error) {
    /* localStorage can be unavailable in private modes; default to expanded. */
  }
})();
