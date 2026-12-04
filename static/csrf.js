// Attach the page's session token only to same-origin mutating requests.
//
// The token is re-read rather than captured once. A page holds its token for
// as long as it is open, but the session underneath can be replaced — most
// often when the session cookie lapses and the remember-me cookie
// re-authenticates, which mints a new token. Every mutation from the open
// page then failed with "Your session changed or expired. Reload the page and
// try again.", and the only cure was reloading by hand. Now a rejected
// mutation fetches the live token and retries once, so the pilot never sees
// it; a genuine auth failure still surfaces, because the retry is attempted
// only once and only when the token actually changed.
(() => {
  const originalFetch = window.fetch.bind(window);
  const meta = document.querySelector('meta[name="csrf-token"]');
  let token = meta ? meta.content : '';

  const sameOriginMutation = (input, options) => {
    const target = new URL(input instanceof Request ? input.url : input, location.href);
    const method = (options.method || (input instanceof Request ? input.method : 'GET')).toUpperCase();
    return target.origin === location.origin && !['GET', 'HEAD', 'OPTIONS'].includes(method);
  };

  const withToken = (input, options) => {
    const headers = new Headers(options.headers || (input instanceof Request ? input.headers : undefined));
    headers.set('X-CSRF-Token', token);
    return {...options, headers};
  };

  async function refreshToken(){
    try {
      const response = await originalFetch('/csrf-token', {headers: {'Accept': 'application/json'}});
      if(!response.ok) return false;
      const fresh = (await response.json()).token || '';
      if(!fresh || fresh === token) return false;   // nothing changed; do not loop
      token = fresh;
      if(meta) meta.content = fresh;
      // Keep any server-rendered form in step, so a normal submit works too.
      for(const field of document.querySelectorAll('input[name="csrf_token"]')) field.value = fresh;
      return true;
    } catch(error) {
      return false;
    }
  }

  window.fetch = async (input, options = {}) => {
    if(!sameOriginMutation(input, options)) return originalFetch(input, options);
    // A Request body can only be consumed once, so a retry would send an
    // empty body. Clone before the first attempt, and only when the input is
    // a Request — the common case here passes a URL plus options, which is
    // freely replayable.
    const replay = input instanceof Request ? input.clone() : input;
    const response = await originalFetch(input, withToken(input, options));
    if(response.status !== 403) return response;
    // Only a token rejection is retried. Read a clone so the caller still
    // gets an unconsumed body when this turns out to be a real 403.
    let stale = false;
    try {
      stale = ((await response.clone().json()).error || '').startsWith('Your session changed');
    } catch(error) {
      stale = false;
    }
    if(!stale || !(await refreshToken())) return response;
    return originalFetch(replay, withToken(replay, options));
  };
})();
