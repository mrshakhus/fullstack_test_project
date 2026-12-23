import type {
  DeleteGuestDataApiGuestSessionDataDeleteData,
  StartGuestSessionApiGuestSessionPostData,
} from './generated/types.gen';
import { apiRequest } from './request';

const path: StartGuestSessionApiGuestSessionPostData['url'] = '/api/guest-session';
const dataPath: DeleteGuestDataApiGuestSessionDataDeleteData['url'] = '/api/guest-session/data';
let pendingSession: Promise<void> | undefined;

export function openGuestSession(): Promise<void> {
  // StrictMode повторяет эффект монтирования: два параллельных POST могли бы выдать разные cookie.
  pendingSession ??= apiRequest(path, { method: 'POST' }).then((response) => {
    if (response.status !== 204) {
      throw new Error(`Guest session API returned HTTP ${response.status}`);
    }
  }).finally(() => { pendingSession = undefined; });
  return pendingSession;
}

export async function deleteGuestData(): Promise<void> {
  const response = await apiRequest(dataPath, { method: 'DELETE' });
  if (response.status !== 204) {
    throw new Error(`Guest data API returned HTTP ${response.status}`);
  }
}
