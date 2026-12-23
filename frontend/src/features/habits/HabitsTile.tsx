import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import type { HabitForDay, HabitListRead, HabitRead } from '../../shared/api/generated/types.gen';
import { createHabit, listHabits, setHabitCompletion } from '../../shared/api/habits';
import { displayDay, shiftDay, weekdayLabel } from '../../shared/lib/calendar-date';
import { HabitHistory } from './HabitHistory';

type Feedback = { kind: 'idle' | 'saving' } | { kind: 'error' | 'saved'; message: string };

function HabitForm({ onCreated }: { onCreated: () => void }) {
  const [name, setName] = useState('');
  const [feedback, setFeedback] = useState<Feedback>({ kind: 'idle' });
  const saving = feedback.kind === 'saving';

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    const trimmed = name.trim();
    if (!trimmed || [...trimmed].length > 100) {
      setFeedback({ kind: 'error', message: 'Введите название длиной от 1 до 100 символов.' });
      return;
    }
    setFeedback({ kind: 'saving' });
    try {
      const habit = await createHabit({ name: trimmed });
      setName('');
      setFeedback({ kind: 'saved', message: `Привычка «${habit.name}» добавлена.` });
      onCreated();
    } catch {
      setFeedback({ kind: 'error', message: 'Не удалось добавить привычку. Название сохранено в поле — попробуйте ещё раз.' });
    }
  }

  return (
    <form className="habit-form" onSubmit={(event) => void submit(event)}>
      <label className="dashboard-label" htmlFor="habit-name">Название привычки</label>
      <div className="habit-form-controls">
        <input className="dashboard-input" id="habit-name" value={name} placeholder="Например, читать 10 минут"
          readOnly={saving} onChange={(event) => {
            setName(event.currentTarget.value);
            setFeedback({ kind: 'idle' });
          }} />
        <button type="submit" className="dashboard-button dashboard-button-primary" aria-disabled={saving}>
          Добавить привычку
        </button>
      </div>
      <div className="dashboard-success" role="status">
        {saving ? 'Добавляем привычку…' : feedback.kind === 'saved' ? feedback.message : ''}
      </div>
      {feedback.kind === 'error' && <p className="dashboard-error" role="alert">{feedback.message}</p>}
    </form>
  );
}

type ListState = { kind: 'loading' } | { kind: 'error' } | { kind: 'ready'; page: HabitListRead };

function withToggledDate(item: HabitForDay, selectedDate: string, completed: boolean): HabitForDay {
  return {
    ...item,
    completed,
    completed_dates: completed
      ? item.completed_dates.includes(selectedDate) ? item.completed_dates : [...item.completed_dates, selectedDate]
      : item.completed_dates.filter((day) => day !== selectedDate),
  };
}

function HabitWeek({ habit, date }: { habit: HabitForDay; date: string }) {
  const weekDays = Array.from({ length: 7 }, (_, index) => shiftDay(date, index - 6));
  const completedCount = weekDays.filter((day) => habit.completed_dates.includes(day)).length;
  return (
    <div className="habit-week" role="img"
      aria-label={`Отметки за неделю: ${habit.name} — выполнено ${completedCount} из 7`}>
      {weekDays.map((day) => (
        <span key={day} className="habit-week-day" data-selected={day === date}
          data-completed={habit.completed_dates.includes(day)}>
          <span className="habit-week-dot" aria-hidden="true" />
          <span aria-hidden="true">{weekdayLabel(day)}</span>
        </span>
      ))}
    </div>
  );
}
type DayProps = {
  date: string;
  pendingByDate: Map<string, Promise<void>>;
  historyId?: string;
  onToggleHistory: (habit: HabitRead, opener: HTMLButtonElement) => void;
  onCompletionSaved: (habitId: string) => void;
};

function HabitsForDay({ date, pendingByDate, historyId, onToggleHistory, onCompletionSaved }: DayProps) {
  const [list, setList] = useState<ListState>({ kind: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const [more, setMore] = useState<'idle' | 'loading' | 'error'>('idle');
  const [savingHabit, setSavingHabit] = useState<string>();
  const [failedHabit, setFailedHabit] = useState<string>();

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      // Если вернулись на день до ответа на запись, читаем этот день только после её завершения.
      await pendingByDate.get(date)?.catch(() => undefined);
      if (controller.signal.aborted) return;
      try {
        const page = await listHabits({ date }, controller.signal);
        if (!controller.signal.aborted) setList({ kind: 'ready', page });
      } catch {
        if (!controller.signal.aborted) setList({ kind: 'error' });
      }
    }
    void load();
    return () => controller.abort();
  }, [date, attempt, pendingByDate]);

  async function showMore(offset: number) {
    if (more === 'loading') return;
    setMore('loading');
    try {
      const next = await listHabits({ date, offset });
      setList((current) => current.kind === 'ready'
        ? { kind: 'ready', page: { ...next, items: [...current.page.items, ...next.items] } } : current);
      setMore('idle');
    } catch {
      setMore('error');
    }
  }

  async function toggle(habit: HabitForDay) {
    if (pendingByDate.has(date)) return;
    const completed = !habit.completed;
    const request = setHabitCompletion({ habit_id: habit.id, date }, completed);
    pendingByDate.set(date, request);
    setSavingHabit(habit.id);
    setFailedHabit(undefined);
    try {
      await request;
      setList((current) => current.kind === 'ready' ? {
        kind: 'ready', page: {
          ...current.page,
          items: current.page.items.map((item) => item.id === habit.id ? withToggledDate(item, date, completed) : item),
        },
      } : current);
      onCompletionSaved(habit.id);
    } catch {
      setFailedHabit(habit.id);
    } finally {
      pendingByDate.delete(date);
      setSavingHabit(undefined);
    }
  }

  if (list.kind === 'loading') return <p className="dashboard-note" role="status">Загружаем привычки…</p>;
  if (list.kind === 'error') {
    return (
      <>
        <p className="dashboard-error" role="alert">Не удалось загрузить привычки.</p>
        <button className="dashboard-button" type="button" onClick={() => {
          setList({ kind: 'loading' });
          setAttempt((value) => value + 1);
        }}>Повторить загрузку привычек</button>
      </>
    );
  }

  const { items, next_offset: nextOffset } = list.page;
  if (items.length === 0) return <p className="dashboard-empty">Пока нет привычек. Добавьте первую с помощью формы выше.</p>;

  return (
    <>
      <ul className="habit-list" aria-label="Отметки привычек">
        {items.map((habit) => (
          <li key={habit.id} className="habit-card">
            <div className="habit-card-header">
              <label className="habit-check">
                <input type="checkbox" checked={habit.completed} aria-disabled={savingHabit !== undefined}
                  onChange={() => void toggle(habit)} />
                <span>{habit.name}</span>
              </label>
              <button type="button" className="dashboard-button habit-history-toggle" aria-label={`История: ${habit.name}`}
                aria-expanded={historyId === habit.id}
                aria-controls={historyId === habit.id ? 'habit-history' : undefined}
                onClick={(event) => onToggleHistory(habit, event.currentTarget)}>
                <span aria-hidden="true">{historyId === habit.id ? '▴' : '▾'}</span>
              </button>
            </div>
            <HabitWeek habit={habit} date={date} />
            {savingHabit === habit.id && <p className="dashboard-note" role="status">Сохраняем отметку…</p>}
            {failedHabit === habit.id && <p className="dashboard-error" role="alert">
              Не удалось изменить отметку. Повторите действие.
            </p>}
          </li>
        ))}
      </ul>
      {nextOffset !== null && (
        <button className="dashboard-button" type="button" aria-disabled={more === 'loading'}
          onClick={() => void showMore(nextOffset)}>
          {more === 'loading' ? 'Загружаем…' : 'Показать ещё'}
        </button>
      )}
      {more === 'error' && <p className="dashboard-error" role="alert">Не удалось загрузить следующую страницу. Попробуйте ещё раз.</p>}
    </>
  );
}

export function HabitsTile({ selectedDate }: { selectedDate: string }) {
  const [revision, setRevision] = useState(0);
  const [pendingByDate] = useState(() => new Map<string, Promise<void>>());
  const [history, setHistory] = useState<{ habit: HabitRead; revision: number }>();
  const titleRef = useRef<HTMLHeadingElement>(null);
  const historyOpener = useRef<HTMLButtonElement>(null);

  function closeHistory() {
    setHistory(undefined);
    const opener = historyOpener.current;
    if (opener?.isConnected) opener.focus();
    else titleRef.current?.focus();
  }

  function toggleHistory(habit: HabitRead, opener: HTMLButtonElement) {
    if (history?.habit.id === habit.id) {
      closeHistory();
      return;
    }
    historyOpener.current = opener;
    setHistory({ habit, revision: 0 });
  }

  return (
    <section className="dashboard-tile" aria-labelledby="habits-title">
      <h2 id="habits-title" ref={titleRef} tabIndex={-1}>Привычки</h2>
      <p className="dashboard-note">Отметки на <time dateTime={selectedDate}>{displayDay(selectedDate)}</time></p>
      <HabitForm onCreated={() => setRevision((value) => value + 1)} />
      {history && (
        <HabitHistory habit={history.habit} date={selectedDate} revision={history.revision} onClose={closeHistory} />
      )}
      {/* Список сбрасывается при смене дня, выбранная для истории привычка — нет. */}
      <HabitsForDay key={`${selectedDate}:${revision}`} date={selectedDate} pendingByDate={pendingByDate}
        historyId={history?.habit.id} onToggleHistory={toggleHistory}
        onCompletionSaved={(habitId) => setHistory((current) => current?.habit.id === habitId
          ? { ...current, revision: current.revision + 1 } : current)} />
    </section>
  );
}
