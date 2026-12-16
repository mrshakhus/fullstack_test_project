import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import type { InterestCode, ProfileRead, ZodiacSign } from '../../shared/api/generated/types.gen';
import { loadGuestProfile, ProfileApiError, saveGuestProfile } from '../../shared/api/profile';
import { zodiacLabels } from '../../shared/lib/zodiac';
import './profile.css';

const interestLabels = {
  technology: 'Технологии',
  science: 'Наука',
  culture: 'Культура',
  business: 'Бизнес',
  sports: 'Спорт',
  health: 'Здоровье',
  world: 'Мир',
} satisfies Record<InterestCode, string>;

function isInterest(code: string): code is InterestCode {
  return Object.hasOwn(interestLabels, code);
}

const interestCodes = Object.keys(interestLabels).filter(isInterest);

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; profile: ProfileRead | null };

type SaveState =
  | { kind: 'idle' | 'saving' | 'saved' }
  | { kind: 'error'; message: string };

export type SavedProfileState =
  | { kind: 'loading' | 'missing' | 'unavailable' }
  | { kind: 'ready'; interests: readonly InterestCode[]; zodiacSign: ZodiacSign };

type ProfileTileProps = {
  onSavedProfileChange: (state: SavedProfileState) => void;
};

function toSavedProfileState(profile: ProfileRead | null): SavedProfileState {
  return profile === null ? { kind: 'missing' } : {
    kind: 'ready', interests: profile.interests.filter(isInterest), zodiacSign: profile.zodiac_sign,
  };
}

function saveErrorMessage(error: unknown): string {
  if (error instanceof ProfileApiError) {
    if (error.status === 422) {
      return 'Не удалось сохранить профиль. Проверьте дату рождения и выбранные интересы.';
    }
    if (error.status === 401) {
      return 'Гостевая сессия недоступна. Перед обновлением страницы проверьте, что браузер разрешает cookie для DaySpace.';
    }
  }
  return 'Не удалось сохранить профиль. Введённые данные не сброшены — попробуйте ещё раз.';
}

function ProfileForm({ initialProfile, onSavedProfileChange }: ProfileTileProps & { initialProfile: ProfileRead | null }) {
  const [birthDate, setBirthDate] = useState(initialProfile?.birth_date ?? '');
  const [interests, setInterests] = useState(() => initialProfile?.interests.filter(isInterest) ?? []);
  const [savedProfile, setSavedProfile] = useState(initialProfile);
  const [saveState, setSaveState] = useState<SaveState>({ kind: 'idle' });
  const isSaving = saveState.kind === 'saving';
  // Сервер проверяет будущие даты относительно текущей даты UTC.
  const today = new Date().toISOString().slice(0, 10);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isSaving) {
      return;
    }
    setSaveState({ kind: 'saving' });
    try {
      const profile = await saveGuestProfile({ birth_date: birthDate, interests });
      setSavedProfile(profile);
      onSavedProfileChange(toSavedProfileState(profile));
      setSaveState({ kind: 'saved' });
    } catch (error) {
      setSaveState({ kind: 'error', message: saveErrorMessage(error) });
    }
  }

  return (
    <div className="profile-layout">
      <form className="profile-card" onSubmit={(event) => void handleSubmit(event)}>
        <fieldset className="profile-fields" disabled={isSaving}>
          <legend className="profile-section-title">Данные профиля</legend>

          <label className="profile-label" htmlFor="birth-date">Дата рождения</label>
          <input
            className="profile-date"
            id="birth-date"
            type="date"
            required
            max={today}
            value={birthDate}
            onChange={(event) => {
              setBirthDate(event.currentTarget.value);
              setSaveState({ kind: 'idle' });
            }}
          />

          <fieldset className="profile-interests" aria-describedby="interests-hint">
            <legend className="profile-label">Интересы</legend>
            <p className="profile-note" id="interests-hint">Выберите подходящие темы или оставьте список пустым.</p>
            <div className="profile-choices">
              {interestCodes.map((code) => (
                <label key={code} className="profile-choice">
                  <input
                    type="checkbox"
                    checked={interests.includes(code)}
                    onChange={(event) => {
                      const { checked } = event.currentTarget;
                      setInterests((current) => checked
                        ? [...current, code]
                        : current.filter((value) => value !== code));
                      setSaveState({ kind: 'idle' });
                    }}
                  />
                  {interestLabels[code]}
                </label>
              ))}
            </div>
          </fieldset>
        </fieldset>

        <button className="profile-button" type="submit" disabled={isSaving}>
          {isSaving ? 'Сохраняем…' : 'Сохранить профиль'}
        </button>
        <div role="status" className="profile-feedback">
          {isSaving ? 'Сохранение профиля…' : saveState.kind === 'saved' ? 'Профиль сохранён.' : ''}
        </div>
        {saveState.kind === 'error' && <p className="profile-error" role="alert">{saveState.message}</p>}
      </form>

      {savedProfile !== null && (
        <section className="profile-card profile-summary" aria-labelledby="profile-summary-title">
          <h3 className="profile-section-title" id="profile-summary-title">По дате рождения</h3>
          <p className="profile-note">По последней сохранённой дате.</p>
          <dl>
            <div><dt>Возраст (полных лет)</dt><dd>{savedProfile.age}</dd></div>
            <div><dt>Знак зодиака</dt><dd>{zodiacLabels[savedProfile.zodiac_sign]}</dd></div>
          </dl>
        </section>
      )}
    </div>
  );
}

export function ProfileTile({ onSavedProfileChange }: ProfileTileProps) {
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [loadState, setLoadState] = useState<LoadState>({ kind: 'loading' });

  useEffect(() => {
    let active = true;
    void loadGuestProfile().then(
      (profile) => {
        if (active) {
          setLoadState({ kind: 'ready', profile });
          onSavedProfileChange(toSavedProfileState(profile));
        }
      },
      (error: unknown) => {
        if (active) {
          const message = error instanceof ProfileApiError && error.status === 401
            ? 'Гостевая сессия недоступна. Проверьте, что браузер разрешает cookie для DaySpace, и обновите страницу.'
            : 'Не удалось загрузить профиль. Попробуйте ещё раз.';
          setLoadState({ kind: 'error', message });
          onSavedProfileChange({ kind: 'unavailable' });
        }
      },
    );
    return () => { active = false; };
  }, [loadAttempt, onSavedProfileChange]);

  return (
    <section className="dashboard-tile dashboard-profile" aria-labelledby="profile-title">
      <h2 id="profile-title">Гостевой профиль</h2>
      <p className="dashboard-note">Профиль необязателен. Укажите дату рождения и выберите интересные вам темы.</p>

      {loadState.kind === 'loading' && <p className="profile-card" role="status">Загружаем профиль…</p>}
      {loadState.kind === 'error' && (
        <div className="profile-card">
          <p className="profile-error" role="alert">{loadState.message}</p>
          <button className="profile-button" type="button" onClick={() => {
            setLoadState({ kind: 'loading' });
            onSavedProfileChange({ kind: 'loading' });
            setLoadAttempt((attempt) => attempt + 1);
          }}>
            Повторить загрузку
          </button>
        </div>
      )}
      {loadState.kind === 'ready' && (
        <ProfileForm initialProfile={loadState.profile} onSavedProfileChange={onSavedProfileChange} />
      )}
    </section>
  );
}
