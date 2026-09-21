// Attach the page's session token only to same-origin mutating requests.
(() => {
  const originalFetch = window.fetch.bind(window);
  const token = document.querySelector('meta[name="csrf-token"]').content;
  window.fetch = (input, options = {}) => {
    const target = new URL(input instanceof Request ? input.url : input, location.href);
    const method = (options.method || (input instanceof Request ? input.method : 'GET')).toUpperCase();
    if (target.origin === location.origin && !['GET', 'HEAD', 'OPTIONS'].includes(method)) {
      const headers = new Headers(options.headers || (input instanceof Request ? input.headers : undefined));
      headers.set('X-CSRF-Token', token);
      options = {...options, headers};
    }
    return originalFetch(input, options);
  };
})();
