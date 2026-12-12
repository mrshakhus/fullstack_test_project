import { useEffect, useRef, useState } from 'react';
import type { HabitRead } from '../../shared/api/generated/types.gen';
import { loadHabitHistory } from '../../shared/api/habits';
import { displayDay, shiftDay } from '../../shared/lib/calendar-date';

type HistoryState = { kind: 'loading' } | { kind: 'error' } | { kind: 'ready'; dates: string[] };

function HistoryContent({ habitId, date, fromDate }: { habitId: string; date: string; fromDate: string }) {
  const [history, setHistory] = useState<HistoryState>({ kind: 'loading' });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    queueMicrotask(() => {
      if (controller.signal.aborted) return;
      void loadHabitHistory({ habit_id: habitId }, { from_date: fromDate, to_date: date }, controller.signal).then(
        ({ completed_dates }) => {
          if (!controller.signal.aborted) setHistory({ kind: 'ready', dates: completed_dates });
        },
        () => { if (!controller.signal.aborted) setHistory({ kind: 'error' }); },
      );
    });
    return () => controller.abort();
  }, [habitId, date, fromDate, attempt]);

  if (history.kind === 'loading') return <p className="dashboard-note" role="status">Загружаем историю…</p>;
  if (history.kind === 'error') {
    return (
      <>
        <p className="dashboard-error" role="alert">Не удалось загрузить историю.</p>
        <button type="button" className="dashboard-button" onClick={() => {
          setHistory({ kind: 'loading' });
          setAttempt((value) => value + 1);
        }}>Повторить загрузку истории</button>
      </>
    );
  }
  if (history.dates.length === 0) return <p className="dashboard-note">За этот период отметок нет.</p>;
  return <ul>{history.dates.map((day) => <li key={day}><time dateTime={day}>{displayDay(day)}</time></li>)}</ul>;
}

type HabitHistoryProps = { habit: HabitRead; date: string; revision: number; onClose: () => void };

export function HabitHistory({ habit, date, revision, onClose }: HabitHistoryProps) {
  const fromDate = shiftDay(date, -6);
  const habitId = habit.id;
  const titleRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => { titleRef.current?.focus(); }, [habitId]);

  return (
    <section className="habit-history" id="habit-history" aria-labelledby="habit-history-title">
      <h3 id="habit-history-title" ref={titleRef} tabIndex={-1}>История: {habit.name}</h3>
      <p className="dashboard-note">С <time dateTime={fromDate}>{displayDay(fromDate)}</time>{' '}
        по <time dateTime={date}>{displayDay(date)}</time> включительно.</p>
      <HistoryContent key={`${habitId}:${date}:${revision}`} habitId={habitId} date={date} fromDate={fromDate} />
      <button type="button" className="dashboard-button habit-history-close" onClick={onClose}>Закрыть историю</button>
    </section>
  );
}
