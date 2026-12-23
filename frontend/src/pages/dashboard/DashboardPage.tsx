import { useCallback, useEffect, useState } from 'react';
import { DailyTile } from '../../features/daily/DailyTile';
import { DiceTile } from '../../features/dice/DiceTile';
import { HabitsTile } from '../../features/habits/HabitsTile';
import { NewsAdminTile } from '../../features/news-admin/NewsAdminTile';
import { NewsTile } from '../../features/news/NewsTile';
import { ProfileTile, type SavedProfileState } from '../../features/profile/ProfileTile';
import { TarotTile } from '../../features/tarot/TarotTile';
import { openGuestSession } from '../../shared/api/guest-session';
import { firstDay, lastDay, localToday, shiftDay } from '../../shared/lib/calendar-date';
import './dashboard.css';

type SessionState = 'loading' | 'ready' | 'error';

export function DashboardPage() {
  const [selectedDate, setSelectedDate] = useState(localToday);
  const [todayPresses, setTodayPresses] = useState(0);
  const [session, setSession] = useState<SessionState>('loading');
  const [sessionAttempt, setSessionAttempt] = useState(0);
  const [savedProfile, setSavedProfile] = useState<SavedProfileState>({ kind: 'loading' });
  const [newsReloadKey, setNewsReloadKey] = useState(0);
  const [guestDataRevision, setGuestDataRevision] = useState(0);

  const reloadNews = useCallback(() => {
    setNewsReloadKey((key) => key + 1);
  }, []);

  const handleSavedProfileChange = useCallback((state: SavedProfileState) => {
    setSavedProfile(state);
    if (state.kind === 'ready') reloadNews();
  }, [reloadNews]);

  const handleGuestDataReset = useCallback(() => {
    setSavedProfile({ kind: 'missing' });
    setGuestDataRevision((revision) => revision + 1);
    reloadNews();
  }, [reloadNews]);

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
        <h1 className="dashboard-brand">DaySpace</h1>
        <p>Выбирайте день, отмечайте привычки и возвращайтесь к своей истории.</p>
      </header>

      <DailyTile selectedDate={selectedDate} profile={session === 'error' ? { kind: 'unavailable' } : savedProfile} />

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
        {session === 'ready' && <ProfileTile onSavedProfileChange={handleSavedProfileChange} onGuestDataReset={handleGuestDataReset} />}

        <section className="dashboard-tile dashboard-calendar" aria-labelledby="calendar-title">
          <h2 id="calendar-title">Календарь</h2>
          <p className="dashboard-note">Выберите день для отметок привычек, установки, гороскопа, кубика и Таро.</p>
          <label className="dashboard-label" htmlFor="selected-date">Выбранная дата</label>
          <input className="dashboard-input" id="selected-date" type="date" min={firstDay} max={lastDay}
            value={selectedDate} onChange={(event) => {
              const { value, validity } = event.currentTarget;
              if (value && validity.valid) setSelectedDate(value);
            }} />
          <div className="calendar-actions">
            <button type="button" className="dashboard-button" aria-label="Предыдущий день" disabled={selectedDate === firstDay}
              onClick={() => setSelectedDate((day) => shiftDay(day, -1))}>←</button>
            <button type="button" className="dashboard-button calendar-today-button" onClick={() => {
              setSelectedDate(localToday());
              setTodayPresses((value) => value + 1);
            }}>Сегодня</button>
            <button type="button" className="dashboard-button" aria-label="Следующий день" disabled={selectedDate === lastDay}
              onClick={() => setSelectedDate((day) => shiftDay(day, 1))}>→</button>
          </div>
        </section>

        {session === 'ready' && <HabitsTile key={guestDataRevision} selectedDate={selectedDate} todayPresses={todayPresses} />}
        <div className="dashboard-games">
          <DiceTile selectedDate={selectedDate} />
          <TarotTile selectedDate={selectedDate} />
        </div>
        <NewsAdminTile canManage={session === 'ready'} onNewsChanged={reloadNews} />
        <NewsTile
          savedProfileInterests={savedProfile.kind === 'ready' ? savedProfile.interests : undefined}
          reloadKey={newsReloadKey}
        />
      </div>
    </main>
  );
}
