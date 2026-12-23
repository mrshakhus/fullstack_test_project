import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import type { NewsTopic, ProfileRead, ZodiacSign } from '../../shared/api/generated/types.gen';
import { deleteGuestData } from '../../shared/api/guest-session';
import { loadGuestProfile, ProfileApiError, saveGuestProfile } from '../../shared/api/profile';
import { ConfirmDeleteDialog } from '../../shared/ui/ConfirmDeleteDialog';
import { TrashIcon } from '../../shared/ui/TrashIcon';
import { isNewsTopic, newsTopicCodes, newsTopicLabels } from '../../shared/lib/news-topics';
import { zodiacLabels } from '../../shared/lib/zodiac';
import './profile.css';

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; profile: ProfileRead | null };

type SaveState =
  | { kind: 'idle' | 'saving' | 'saved' }
  | { kind: 'error'; message: string };

export type SavedProfileState =
  | { kind: 'loading' | 'missing' | 'unavailable' }
  | { kind: 'ready'; interests: readonly NewsTopic[]; zodiacSign: ZodiacSign };

type ProfileTileProps = {
  onSavedProfileChange: (state: SavedProfileState) => void;
  onGuestDataReset: () => void;
};

function toSavedProfileState(profile: ProfileRead | null): SavedProfileState {
  return profile === null ? { kind: 'missing' } : {
    kind: 'ready', interests: profile.interests.filter(isNewsTopic), zodiacSign: profile.zodiac_sign,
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

function ProfileForm({ initialProfile, onSavedProfileChange, onGuestDataReset }: ProfileTileProps & { initialProfile: ProfileRead | null }) {
  const [birthDate, setBirthDate] = useState(initialProfile?.birth_date ?? '');
  const [interests, setInterests] = useState(() => initialProfile?.interests.filter(isNewsTopic) ?? []);
  const [savedProfile, setSavedProfile] = useState(initialProfile);
  const [saveState, setSaveState] = useState<SaveState>({ kind: 'idle' });
  const [deletingData, setDeletingData] = useState(false);
  const [failedDataReset, setFailedDataReset] = useState(false);
  const deleteDialogRef = useRef<HTMLDialogElement>(null);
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

  function openResetDialog() {
    if (isSaving || deletingData) return;
    setFailedDataReset(false);
    deleteDialogRef.current?.showModal();
  }

  function closeResetDialog() {
    if (deletingData) return;
    deleteDialogRef.current?.close();
  }

  async function resetGuestData() {
    if (deletingData) return;
    setDeletingData(true);
    setFailedDataReset(false);
    try {
      await deleteGuestData();
    } catch {
      setDeletingData(false);
      setFailedDataReset(true);
      return;
    }
    setDeletingData(false);
    deleteDialogRef.current?.close();
    onGuestDataReset();
  }

  return (
    <div className="profile-layout">
      <form className="profile-card" onSubmit={(event) => void handleSubmit(event)}>
        <fieldset className="profile-fields" disabled={isSaving}>
          <div className="profile-birth-row">
            <div className="profile-birth-field">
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
            </div>
            {savedProfile !== null && (
              <section className="profile-derived" aria-label="По дате рождения">
                <dl className="profile-derived-values">
                  <div><dt>Возраст:</dt><dd>{savedProfile.age}</dd></div>
                  <div><dt>Знак:</dt><dd>{zodiacLabels[savedProfile.zodiac_sign]}</dd></div>
                </dl>
              </section>
            )}
          </div>

          <fieldset className="profile-interests" aria-describedby="interests-hint">
            <legend className="profile-label">Интересы</legend>
            <p className="profile-note" id="interests-hint">Выберите подходящие темы или оставьте список пустым.</p>
            <div className="profile-choices">
              {newsTopicCodes.map((code) => (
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
                  {newsTopicLabels[code]}
                </label>
              ))}
            </div>
          </fieldset>
        </fieldset>

        <div className="profile-actions">
          <button className="profile-button profile-danger-button profile-reset-button" type="button"
            aria-label="Сбросить все данные" data-tooltip="Сбросить все данные"
            aria-disabled={isSaving} onClick={openResetDialog}>
            <TrashIcon />
          </button>
          <span
            role="status"
            className={`profile-save-status${saveState.kind === 'saved' ? ' is-saved' : ''}`}
          >
            {isSaving && <span className="profile-spinner" aria-hidden="true" />}
            {saveState.kind === 'saved' && (
              <svg
                className="profile-saved-icon"
                aria-hidden="true"
                focusable="false"
                viewBox="0 0 24 24"
                width="18"
                height="18"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <path d="M4 12.5 9.5 18 20 6.5" />
              </svg>
            )}
            <span className="profile-visually-hidden">
              {isSaving ? 'Сохранение профиля…' : saveState.kind === 'saved' ? 'Профиль сохранён.' : ''}
            </span>
          </span>
          <button className="profile-button" type="submit" disabled={isSaving}>
            {isSaving ? 'Сохраняем…' : 'Сохранить профиль'}
          </button>
        </div>
        {saveState.kind === 'error' && <p className="profile-error" role="alert">{saveState.message}</p>}
      </form>
      <ConfirmDeleteDialog
        title="Сбросить все данные?"
        description="Профиль, привычки со всеми отметками, а также оценки и веса новостей будут удалены безвозвратно. Гостевой доступ и локальные кубик с таро не затрагиваются."
        confirmLabel="Да, сбросить"
        confirmAriaLabel="Да, сбросить все данные гостя"
        deletingLabel="Сбрасываем данные…"
        deleting={deletingData}
        failed={failedDataReset}
        dialogRef={deleteDialogRef}
        onConfirm={() => void resetGuestData()}
        onCancel={closeResetDialog}
      />
    </div>
  );
}

export function ProfileTile({ onSavedProfileChange, onGuestDataReset }: ProfileTileProps) {
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [loadState, setLoadState] = useState<LoadState>({ kind: 'loading' });
  const titleRef = useRef<HTMLHeadingElement>(null);

  function handleGuestDataReset() {
    onGuestDataReset();
    setLoadState({ kind: 'loading' });
    setLoadAttempt((attempt) => attempt + 1);
    titleRef.current?.focus();
  }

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
      <h2 id="profile-title" ref={titleRef} tabIndex={-1}>Гостевой профиль</h2>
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
        <ProfileForm initialProfile={loadState.profile} onSavedProfileChange={onSavedProfileChange}
          onGuestDataReset={handleGuestDataReset} />
      )}
    </section>
  );
}
