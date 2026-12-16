import { useEffect, useState } from 'react';
import { HabitsTile } from '../../features/habits/HabitsTile';
import { NewsTile } from '../../features/news/NewsTile';
import { ProfileTile } from '../../features/profile/ProfileTile';
import type { InterestCode } from '../../shared/api/generated/types.gen';
import { openGuestSession } from '../../shared/api/guest-session';
import { firstDay, lastDay, localToday, shiftDay } from '../../shared/lib/calendar-date';
import './dashboard.css';

type SessionState = 'loading' | 'ready' | 'error';

export function DashboardPage() {
  const [selectedDate, setSelectedDate] = useState(localToday);
  const [session, setSession] = useState<SessionState>('loading');
  const [sessionAttempt, setSessionAttempt] = useState(0);
  const [savedInterests, setSavedInterests] = useState<readonly InterestCode[]>([]);

  useEffect(() => {
    let active = true;
    void openGuestSession().then(
      () => { if (active) setSession('ready'); },
      () => { if (active) setSession('error'); },
    );
    return () => { active = false; };
  }, [sessionAttempt]);

  return (
    <main className="dashboard">
      <header className="dashboard-header">
        <p className="dashboard-brand">DaySpace</p>
        <h1>Мой день</h1>
        <p>Выбирайте день, отмечайте привычки и возвращайтесь к своей истории.</p>
      </header>

      {session === 'loading' && <p role="status">Открываем гостевую сессию…</p>}
      {session === 'error' && (
        <div className="dashboard-tile dashboard-session-error">
          <p role="alert" className="dashboard-error">Не удалось открыть гостевую сессию.</p>
          <button type="button" className="dashboard-button" onClick={() => {
            setSession('loading');
            setSessionAttempt((attempt) => attempt + 1);
          }}>
            Повторить подключение
          </button>
        </div>
      )}

      <div className="dashboard-grid">
        {session === 'ready' && <ProfileTile onSavedInterestsChange={setSavedInterests} />}

        <section className="dashboard-tile" aria-labelledby="calendar-title">
          <h2 id="calendar-title">Календарь</h2>
          <p className="dashboard-note">Выберите день для отметок привычек.</p>
          <label className="dashboard-label" htmlFor="selected-date">Выбранная дата</label>
          <input className="dashboard-input" id="selected-date" type="date" min={firstDay} max={lastDay}
            value={selectedDate} onChange={(event) => {
              const { value, validity } = event.currentTarget;
              if (value && validity.valid) setSelectedDate(value);
            }} />
          <div className="calendar-actions">
            <button type="button" className="dashboard-button" aria-label="Предыдущий день" disabled={selectedDate === firstDay}
              onClick={() => setSelectedDate((day) => shiftDay(day, -1))}>←</button>
            <button type="button" className="dashboard-button" onClick={() => setSelectedDate(localToday())}>Сегодня</button>
            <button type="button" className="dashboard-button" aria-label="Следующий день" disabled={selectedDate === lastDay}
              onClick={() => setSelectedDate((day) => shiftDay(day, 1))}>→</button>
          </div>
        </section>

        {session === 'ready' && <HabitsTile selectedDate={selectedDate} />}
        <NewsTile savedInterests={savedInterests} />
      </div>
    </main>
  );
}
