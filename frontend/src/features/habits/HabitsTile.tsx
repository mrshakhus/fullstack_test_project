import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import type { HabitForDay, HabitListRead } from '../../shared/api/generated/types.gen';
import { createHabit, listHabits, setHabitCompletion } from '../../shared/api/habits';
import { displayDay, shiftDay, weekdayLabel } from '../../shared/lib/calendar-date';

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

type LoadedPage = { page: HabitListRead; loadedDate: string; loadedRevision: number };
type ListState =
  | { kind: 'loading' }
  | { kind: 'error' }
  | { kind: 'ready'; loaded: LoadedPage; refreshFailed: boolean };

function withToggledDate(item: HabitForDay, toggledDate: string, checked: boolean, selectedDate: string): HabitForDay {
  return {
    ...item,
    completed: toggledDate === selectedDate ? checked : item.completed,
    completed_dates: checked
      ? item.completed_dates.includes(toggledDate) ? item.completed_dates : [...item.completed_dates, toggledDate].sort()
      : item.completed_dates.filter((day) => day !== toggledDate),
  };
}

function HabitWeek({ habit, date, disabled, onToggle }: {
  habit: HabitForDay; date: string; disabled: boolean;
  onToggle: (habit: HabitForDay, day: string) => Promise<void>;
}) {
  const weekDays = Array.from({ length: 7 }, (_, index) => shiftDay(date, index - 6));
  const completedCount = weekDays.filter((day) => habit.completed_dates.includes(day)).length;
  return (
    <div className="habit-week" role="group"
      aria-label={`Отметки за неделю: ${habit.name} — выполнено ${completedCount} из 7`}>
      {weekDays.map((day) => (
        <label key={day} className="habit-week-day">
          <span aria-hidden="true">{Number(day.slice(8))}</span>
          <input type="checkbox" checked={habit.completed_dates.includes(day)}
            aria-label={`${habit.name}, ${displayDay(day)}`} aria-disabled={disabled}
            onChange={() => void onToggle(habit, day)} />
          <span aria-hidden="true">{weekdayLabel(day)}</span>
        </label>
      ))}
    </div>
  );
}
type DayProps = {
  date: string;
  revision: number;
  pendingMarks: Map<string, Promise<void>>;
};

function HabitsForDay({ date, revision, pendingMarks }: DayProps) {
  const [list, setList] = useState<ListState>({ kind: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const [more, setMore] = useState<'idle' | 'loading' | 'error'>('idle');
  const [savingHabits, setSavingHabits] = useState<ReadonlySet<string>>(new Set());
  const [failedHabits, setFailedHabits] = useState<ReadonlySet<string>>(new Set());
  const isRefreshing = list.kind === 'ready'
    && (list.loaded.loadedDate !== date || list.loaded.loadedRevision !== revision);

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      // Если вернулись на другой день до ответа на запись, читаем список только после её завершения.
      await Promise.allSettled(pendingMarks.values());
      if (controller.signal.aborted) return;
      try {
        const page = await listHabits({ date }, controller.signal);
        if (!controller.signal.aborted) {
          setList({
            kind: 'ready',
            loaded: { page, loadedDate: date, loadedRevision: revision },
            refreshFailed: false,
          });
        }
      } catch {
        if (!controller.signal.aborted) {
          setList((current) => current.kind === 'ready' ? { ...current, refreshFailed: true } : { kind: 'error' });
        }
      }
    }
    void load();
    return () => controller.abort();
  }, [date, revision, attempt, pendingMarks]);

  async function showMore(offset: number) {
    if (more === 'loading' || isRefreshing) return;
    setMore('loading');
    try {
      const next = await listHabits({ date, offset });
      setList((current) => current.kind === 'ready'
        && current.loaded.loadedDate === date && current.loaded.loadedRevision === revision
        ? {
          ...current,
          loaded: {
            ...current.loaded,
            page: { ...next, items: [...current.loaded.page.items, ...next.items] },
          },
        } : current);
      setMore('idle');
    } catch {
      setMore('error');
    }
  }

  async function toggle(habit: HabitForDay, toggledDate: string) {
    if (isRefreshing || savingHabits.has(habit.id)) return;
    const pendingKey = `${habit.id}:${toggledDate}`;
    const checked = !habit.completed_dates.includes(toggledDate);
    const request = setHabitCompletion({ habit_id: habit.id, date: toggledDate }, checked);
    pendingMarks.set(pendingKey, request);
    setSavingHabits((current) => new Set(current).add(habit.id));
    setFailedHabits((current) => {
      const next = new Set(current);
      next.delete(habit.id);
      return next;
    });
    try {
      await request;
      setList((current) => current.kind === 'ready' ? {
        ...current,
        loaded: {
          ...current.loaded,
          page: {
            ...current.loaded.page,
            items: current.loaded.page.items.map((item) => item.id === habit.id
              ? withToggledDate(item, toggledDate, checked, current.loaded.page.date) : item),
          },
        },
      } : current);
    } catch {
      setFailedHabits((current) => new Set(current).add(habit.id));
    } finally {
      pendingMarks.delete(pendingKey);
      setSavingHabits((current) => {
        const next = new Set(current);
        next.delete(habit.id);
        return next;
      });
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

  const { page } = list.loaded;
  const { items, next_offset: nextOffset } = page;
  if (items.length === 0) return <p className="dashboard-empty">Пока нет привычек. Добавьте первую с помощью формы выше.</p>;

  return (
    <>
      {list.refreshFailed && (
        <>
          <p className="dashboard-error" role="alert">Не удалось загрузить привычки.</p>
          <button className="dashboard-button" type="button" onClick={() => setAttempt((value) => value + 1)}>
            Повторить загрузку привычек
          </button>
        </>
      )}
      <ul className="habit-list" aria-label="Отметки привычек" aria-busy={isRefreshing}>
        {items.map((habit) => (
          <li key={habit.id} className="habit-card">
            <span className="habit-name">{habit.name}</span>
            <HabitWeek habit={habit} date={page.date} disabled={savingHabits.has(habit.id) || isRefreshing} onToggle={toggle} />
            <p className="habit-visually-hidden" role="status">{savingHabits.has(habit.id) ? 'Сохраняем отметку…' : ''}</p>
            {failedHabits.has(habit.id) && <p className="dashboard-error" role="alert">
              Не удалось изменить отметку. Повторите действие.
            </p>}
          </li>
        ))}
      </ul>
      {nextOffset !== null && (
        <button className="dashboard-button" type="button" aria-disabled={more === 'loading' || isRefreshing}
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
  const [pendingMarks] = useState(() => new Map<string, Promise<void>>());

  return (
    <section className="dashboard-tile" aria-labelledby="habits-title">
      <h2 id="habits-title">Привычки</h2>
      <p className="dashboard-note">Отметки на <time dateTime={selectedDate}>{displayDay(selectedDate)}</time></p>
      <HabitForm onCreated={() => setRevision((value) => value + 1)} />
      {/* При смене дня прежний список остаётся видимым до загрузки новой страницы. */}
      <HabitsForDay date={selectedDate} revision={revision} pendingMarks={pendingMarks} />
    </section>
  );
}
