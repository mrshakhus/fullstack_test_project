export function apiRequest(path: `/api/${string}`, init?: RequestInit) {
  const timeout = AbortSignal.timeout(10_000);
  return fetch(path, {
    ...init,
    mode: 'same-origin',
    credentials: 'same-origin',
    signal: init?.signal ? AbortSignal.any([init.signal, timeout]) : timeout,
  });
}
