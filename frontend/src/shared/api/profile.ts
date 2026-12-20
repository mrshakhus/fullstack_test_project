import type {
  GetProfileApiProfileGetData,
  ProfileRead,
  ProfileWrite,
  ZodiacSign,
} from './generated/types.gen';
import { isNewsTopic } from '../lib/news-topics';
import { apiRequest } from './request';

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

function isProfile(value: unknown): value is ProfileRead {
  return typeof value === 'object' && value !== null
    && 'birth_date' in value && typeof value.birth_date === 'string'
    && /^\d{4}-\d{2}-\d{2}$/.test(value.birth_date)
    && 'interests' in value && Array.isArray(value.interests)
    && value.interests.every((code: unknown) => typeof code === 'string' && isNewsTopic(code))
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

async function fetchProfile(): Promise<ProfileRead | null> {
  const response = await apiRequest(profilePath);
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
  pendingLoad ??= fetchProfile().finally(() => {
    pendingLoad = undefined;
  });
  return pendingLoad;
}

export async function saveGuestProfile(profile: ProfileWrite): Promise<ProfileRead> {
  const response = await apiRequest(profilePath, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(profile),
  });
  if (response.status !== 200 && response.status !== 201) {
    throw new ProfileApiError(response.status);
  }
  return readProfile(response);
}
