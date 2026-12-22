export function apiRequest(path: `/api/${string}`, init?: RequestInit, timeoutMs = 10_000) {
  const timeout = AbortSignal.timeout(timeoutMs);
  return fetch(path, {
    ...init,
    mode: 'same-origin',
    credentials: 'same-origin',
    signal: init?.signal ? AbortSignal.any([init.signal, timeout]) : timeout,
  });
}
