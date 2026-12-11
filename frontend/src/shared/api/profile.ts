import type {
  GetProfileApiProfileGetData,
  ProfileRead,
  ProfileWrite,
  StartGuestSessionApiGuestSessionPostData,
  ZodiacSign,
} from './generated/types.gen';

const guestSessionPath: StartGuestSessionApiGuestSessionPostData['url'] = '/api/guest-session';
const profilePath: GetProfileApiProfileGetData['url'] = '/api/profile';
const zodiacSigns: readonly ZodiacSign[] = [
  'aquarius', 'pisces', 'aries', 'taurus', 'gemini', 'cancer',
  'leo', 'virgo', 'libra', 'scorpio', 'sagittarius', 'capricorn',
];

export class ProfileApiError extends Error {
  constructor(readonly status: number) {
    super(`Guest profile API returned HTTP ${status}`);
  }
}

function request(path: typeof guestSessionPath | typeof profilePath, init?: RequestInit) {
  return fetch(path, {
    ...init,
    mode: 'same-origin',
    credentials: 'same-origin',
    signal: AbortSignal.timeout(10_000),
  });
}

function isProfile(value: unknown): value is ProfileRead {
  return typeof value === 'object' && value !== null
    && 'birth_date' in value && typeof value.birth_date === 'string'
    && /^\d{4}-\d{2}-\d{2}$/.test(value.birth_date)
    && 'interests' in value && Array.isArray(value.interests)
    && value.interests.every((code: unknown) => typeof code === 'string')
    && 'age' in value && typeof value.age === 'number' && Number.isInteger(value.age) && value.age >= 0
    && 'zodiac_sign' in value && zodiacSigns.some((sign) => sign === value.zodiac_sign);
}

async function readProfile(response: Response): Promise<ProfileRead> {
  const body: unknown = await response.json();
  if (!isProfile(body)) {
    throw new Error('Unexpected guest profile response');
  }
  return body;
}

async function startSessionAndReadProfile(): Promise<ProfileRead | null> {
  const session = await request(guestSessionPath, { method: 'POST' });
  if (session.status !== 204) {
    throw new ProfileApiError(session.status);
  }

  const response = await request(profilePath);
  if (response.status === 404) {
    return null;
  }
  if (response.status !== 200) {
    throw new ProfileApiError(response.status);
  }
  return readProfile(response);
}

let pendingLoad: Promise<ProfileRead | null> | undefined;

export function loadGuestProfile(): Promise<ProfileRead | null> {
  // StrictMode повторяет эффект монтирования: два параллельных POST могли бы выдать разные cookie.
  pendingLoad ??= startSessionAndReadProfile().finally(() => {
    pendingLoad = undefined;
  });
  return pendingLoad;
}

export async function saveGuestProfile(profile: ProfileWrite): Promise<ProfileRead> {
  const response = await request(profilePath, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(profile),
  });
  if (response.status !== 200 && response.status !== 201) {
    throw new ProfileApiError(response.status);
  }
  return readProfile(response);
}
