export class ApiError extends Error {
  constructor(message, status, requestId, retryAfter) {
    super(message);
    this.status = status;
    this.requestId = requestId;
    this.retryAfter = retryAfter;
  }
}

export async function request(path, { method = 'GET', body, signal, apiKey } = {}) {
  const headers = new Headers();
  if (body !== undefined) headers.set('Content-Type', 'application/json');
  let response;
  try {
    if (apiKey) headers.set('X-API-Key', apiKey);
    response = await fetch(`/api${path}`, {
      method,
      credentials: apiKey ? 'omit' : 'same-origin',
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new ApiError('Could not reach TickState. Check your connection and try again.');
  }

  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (response.ok && data) return data;

  throw new ApiError(
    data?.issues?.[0]?.message || data?.message || 'TickState could not complete the request. Try again.',
    response.status,
    response.headers.get('X-Request-ID'),
    response.headers.get('Retry-After'),
  );
}
