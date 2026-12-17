import type { ZodiacSign } from '../../shared/api/generated/types.gen';
import { displayDay } from '../../shared/lib/calendar-date';
import { zodiacLabels } from '../../shared/lib/zodiac';
import { selectAffirmation, selectHoroscope } from './daily-content';
import './daily.css';

type HoroscopeProfile =
  | { kind: 'loading' | 'missing' | 'unavailable' }
  | { kind: 'ready'; zodiacSign: ZodiacSign };

type DailyTileProps = {
  selectedDate: string;
  profile: HoroscopeProfile;
};

export function DailyTile({ selectedDate, profile }: DailyTileProps) {
  return (
    <section className="dashboard-tile dashboard-daily" aria-label="Развлекательные тексты">
      <p className="daily-meta">
        <time dateTime={selectedDate}>{displayDay(selectedDate)}</time>
        <span>Для развлечения</span>
      </p>

      <div className="daily-grid">
        <section aria-labelledby="affirmation-title">
          <h2 id="affirmation-title">Установка дня</h2>
          <p>{selectAffirmation(selectedDate)}</p>
        </section>
        <section aria-labelledby="horoscope-title">
          <h2 id="horoscope-title">Гороскоп</h2>
          {profile.kind === 'loading' && <p role="status">Ждём загрузки профиля…</p>}
          {profile.kind === 'missing' && <p>Сохраните дату рождения в гостевом профиле.</p>}
          {profile.kind === 'unavailable' && <p>Гороскоп недоступен: не удалось загрузить профиль.</p>}
          {profile.kind === 'ready' && (
            <p>
              <span className="daily-sign">{zodiacLabels[profile.zodiacSign]}</span>
              {' — '}{selectHoroscope(selectedDate, profile.zodiacSign)}
            </p>
          )}
        </section>
      </div>
    </section>
  );
}
