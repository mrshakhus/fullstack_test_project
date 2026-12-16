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
    <section className="dashboard-tile dashboard-daily" aria-labelledby="daily-title">
      <h2 id="daily-title">На этот день</h2>
      <p className="daily-meta">
        <time dateTime={selectedDate}>{displayDay(selectedDate)}</time>
        <span className="daily-badge">Для развлечения</span>
      </p>

      <div className="daily-grid">
        <section className="daily-card" aria-labelledby="affirmation-title">
          <h3 id="affirmation-title">Установка дня</h3>
          <p>{selectAffirmation(selectedDate)}</p>
        </section>
        <section className="daily-card" aria-labelledby="horoscope-title">
          <h3 id="horoscope-title">Гороскоп</h3>
          {profile.kind === 'loading' && <p role="status">Ждём загрузки профиля…</p>}
          {profile.kind === 'missing' && <p>Сохраните дату рождения в гостевом профиле.</p>}
          {profile.kind === 'unavailable' && <p>Гороскоп недоступен: не удалось загрузить профиль.</p>}
          {profile.kind === 'ready' && (
            <>
              <p className="daily-sign">{zodiacLabels[profile.zodiacSign]}</p>
              <p>{selectHoroscope(selectedDate, profile.zodiacSign)}</p>
            </>
          )}
        </section>
      </div>
    </section>
  );
}
