import { useEffect, useRef, useState } from 'react';
import type { FormEvent, RefObject } from 'react';
import type { HabitForDay, HabitListRead } from '../../shared/api/generated/types.gen';
import { createHabit, deleteHabit, listHabits, loadHabitMonth, setHabitCompletion } from '../../shared/api/habits';
import { displayDay, monthEnd, monthLabel, monthStart, shiftDay, shiftMonth, weekdayLabel } from '../../shared/lib/calendar-date';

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
type LoadedMonth = { habitId: string; monthStart: string; dates: string[] };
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

function HabitTrashIcon({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d="M3 6h18" />
      <path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2" />
      <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" />
      <path d="M10 11v6" />
      <path d="M14 11v6" />
    </svg>
  );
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
function HabitDeleteDialog({ habitName, deleting, failed, dialogRef, onConfirm, onCancel }: {
  habitName: string;
  deleting: boolean;
  failed: boolean;
  dialogRef: RefObject<HTMLDialogElement | null>;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <dialog ref={dialogRef} className="habit-delete-dialog"
      aria-labelledby="habit-delete-title" aria-describedby="habit-delete-text"
      onClick={(event) => {
        if (event.target === event.currentTarget) onCancel();
      }}>
      <div className="habit-delete-dialog-icon" aria-hidden="true">
        <HabitTrashIcon size={24} />
      </div>
      <h3 id="habit-delete-title">Удалить привычку?</h3>
      <p id="habit-delete-text">«{habitName}» и все её отметки будут удалены безвозвратно.</p>
      {failed && <p className="dashboard-error" role="alert">Не удалось удалить привычку. Попробуйте ещё раз.</p>}
      <p className="habit-visually-hidden" role="status">{deleting ? 'Удаляем привычку…' : ''}</p>
      <div className="habit-delete-dialog-actions">
        <button type="button" className="dashboard-button" autoFocus aria-disabled={deleting} onClick={onCancel}>
          Отмена
        </button>
        <button type="button" className="dashboard-button habit-delete-confirm-button"
          aria-label={`Да, удалить привычку: ${habitName}`} aria-disabled={deleting} onClick={onConfirm}>
          Да, удалить
        </button>
      </div>
    </dialog>
  );
}

function HabitMonthPanel({ habitName, monthStartDate, loaded, stale, failed, disabled, deleteDisabled, titleRef, onPreviousMonth, onNextMonth, onToggleDay, onCollapse, onRetry, onDeleteClick }: {
  habitName: string;
  monthStartDate: string;
  loaded: LoadedMonth | undefined;
  stale: boolean;
  failed: boolean;
  disabled: boolean;
  deleteDisabled: boolean;
  titleRef: RefObject<HTMLHeadingElement | null>;
  onPreviousMonth: () => void;
  onNextMonth: () => void;
  onToggleDay: (day: string) => Promise<void>;
  onCollapse: () => void;
  onRetry: () => void;
  onDeleteClick: () => void;
}) {
  const displayMonthStart = loaded?.monthStart ?? monthStartDate;
  const monthDays = Array.from({ length: 31 }, (_, index) => shiftDay(displayMonthStart, index))
    .filter((day) => day <= monthEnd(displayMonthStart));
  const leadingBlanks = (new Date(`${displayMonthStart}T00:00:00Z`).getUTCDay() + 6) % 7;
  const dates = loaded?.dates ?? [];
  const completedCount = monthDays.filter((day) => dates.includes(day)).length;
  return (
    <section className="habit-month-panel" id="habit-month-panel" aria-labelledby="habit-month-title" aria-busy={stale}>
      <div className="habit-month-panel-header">
        <button type="button" className="dashboard-button habit-month-toggle habit-delete-button"
          aria-label={`Удалить привычку: ${habitName}`} aria-disabled={deleteDisabled} onClick={onDeleteClick}>
          <HabitTrashIcon />
        </button>
        <h3 id="habit-month-title" ref={titleRef} tabIndex={-1}>{habitName}</h3>
        <button type="button" className="dashboard-button habit-month-toggle"
          aria-label={`Свернуть месяц: ${habitName}`} aria-expanded={true} aria-controls="habit-month-panel"
          onClick={onCollapse}>
          <span aria-hidden="true">▴</span>
        </button>
      </div>
      <div className="habit-month-controls">
        <button type="button" className="dashboard-button habit-month-toggle" aria-label="Предыдущий месяц" onClick={onPreviousMonth}>
          <span aria-hidden="true">←</span>
        </button>
        <span className="habit-month-title">{monthLabel(displayMonthStart)}</span>
        <button type="button" className="dashboard-button habit-month-toggle" aria-label="Следующий месяц" onClick={onNextMonth}>
          <span aria-hidden="true">→</span>
        </button>
      </div>
      {failed && (
        <>
          <p className="dashboard-error" role="alert">Не удалось загрузить месяц.</p>
          <button className="dashboard-button" type="button" onClick={onRetry}>Повторить загрузку месяца</button>
        </>
      )}
      {loaded ? (
        <>
          <div className="habit-month-weekdays" aria-hidden="true">
            {['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'].map((label) => <span key={label}>{label}</span>)}
          </div>
          <div className="habit-month-grid" role="group"
            aria-label={`Отметки за месяц: ${habitName}, ${monthLabel(displayMonthStart)} — выполнено ${completedCount} из ${monthDays.length}`}>
            {Array.from({ length: leadingBlanks }, (_, index) => (
              <span key={`blank-${index}`} className="habit-month-blank" aria-hidden="true" />
            ))}
            {monthDays.map((day) => (
              <label key={day} className="habit-week-day">
                <span aria-hidden="true">{Number(day.slice(8))}</span>
                <input type="checkbox" checked={dates.includes(day)}
                  aria-label={`${habitName}, ${displayDay(day)}`} aria-disabled={disabled}
                  onChange={() => void onToggleDay(day)} />
              </label>
            ))}
          </div>
        </>
      ) : !failed && <p className="dashboard-note" role="status">Загружаем месяц…</p>}
    </section>
  );
}

type DayProps = {
  date: string;
  revision: number;
  todayPresses: number;
  pendingMarks: Map<string, Promise<void>>;
  onHabitDeleted: () => void;
};

function HabitsForDay({ date, revision, todayPresses, pendingMarks, onHabitDeleted }: DayProps) {
  const [list, setList] = useState<ListState>({ kind: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const [more, setMore] = useState<'idle' | 'loading' | 'error'>('idle');
  const [savingHabits, setSavingHabits] = useState<ReadonlySet<string>>(new Set());
  const [failedHabits, setFailedHabits] = useState<ReadonlySet<string>>(new Set());
  const [expandedHabit, setExpandedHabit] = useState<{ id: string; name: string }>();
  const [viewedMonth, setViewedMonth] = useState(() => monthStart(date));
  const [loadedMonth, setLoadedMonth] = useState<LoadedMonth>();
  const [monthFailed, setMonthFailed] = useState(false);
  const [monthAttempt, setMonthAttempt] = useState(0);
  const [focusExpandForId, setFocusExpandForId] = useState<string>();
  const deleteDialogRef = useRef<HTMLDialogElement>(null);
  const [deletingDelete, setDeletingDelete] = useState(false);
  const [failedDelete, setFailedDelete] = useState(false);
  const monthTitleRef = useRef<HTMLHeadingElement>(null);
  const isRefreshing = list.kind === 'ready'
    && (list.loaded.loadedDate !== date || list.loaded.loadedRevision !== revision);
  const expandedId = expandedHabit?.id;
  const isMonthStale = expandedId !== undefined
    && (loadedMonth?.habitId !== expandedId || loadedMonth.monthStart !== viewedMonth);
  const syncKey = `${date}:${todayPresses}`;
  const [prevSyncKey, setPrevSyncKey] = useState(syncKey);
  if (prevSyncKey !== syncKey) {
    setPrevSyncKey(syncKey);
    if (expandedId !== undefined) setViewedMonth(monthStart(date));
  }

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

  useEffect(() => {
    if (expandedId !== undefined) monthTitleRef.current?.focus();
  }, [expandedId]);

  useEffect(() => {
    if (expandedId === undefined && focusExpandForId !== undefined) {
      document.getElementById(`habit-expand-${focusExpandForId}`)?.focus();
    }
  }, [expandedId, focusExpandForId]);

  useEffect(() => {
    if (expandedId === undefined) return;
    const habitId = expandedId;
    const controller = new AbortController();
    async function loadMonth() {
      setMonthFailed(false);
      await Promise.allSettled(pendingMarks.values());
      if (controller.signal.aborted) return;
      try {
        const { completed_dates } = await loadHabitMonth(
          { habit_id: habitId },
          { from_date: viewedMonth, to_date: monthEnd(viewedMonth) },
          controller.signal,
        );
        if (!controller.signal.aborted) {
          setLoadedMonth({ habitId, monthStart: viewedMonth, dates: completed_dates });
        }
      } catch {
        if (!controller.signal.aborted) setMonthFailed(true);
      }
    }
    void loadMonth();
    return () => controller.abort();
  }, [expandedId, viewedMonth, monthAttempt, pendingMarks]);

  function expandHabit(habit: HabitForDay) {
    setExpandedHabit({ id: habit.id, name: habit.name });
    setViewedMonth(monthStart(date));
    setFailedDelete(false);
  }

  function collapseMonth() {
    if (expandedHabit) setFocusExpandForId(expandedHabit.id);
    setExpandedHabit(undefined);
    setFailedDelete(false);
  }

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

  async function persistMark(habitId: string, toggledDate: string, checked: boolean): Promise<boolean> {
    if (isRefreshing || [...pendingMarks.keys()].some((key) => key.startsWith(`${habitId}:`))) return false;
    const pendingKey = `${habitId}:${toggledDate}`;
    const request = setHabitCompletion({ habit_id: habitId, date: toggledDate }, checked);
    pendingMarks.set(pendingKey, request);
    setSavingHabits((current) => new Set(current).add(habitId));
    setFailedHabits((current) => {
      const next = new Set(current);
      next.delete(habitId);
      return next;
    });
    try {
      await request;
      return true;
    } catch {
      setFailedHabits((current) => new Set(current).add(habitId));
      return false;
    } finally {
      pendingMarks.delete(pendingKey);
      setSavingHabits((current) => {
        const next = new Set(current);
        next.delete(habitId);
        return next;
      });
    }
  }

  async function toggle(habit: HabitForDay, toggledDate: string) {
    const checked = !habit.completed_dates.includes(toggledDate);
    if (!(await persistMark(habit.id, toggledDate, checked))) return;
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
  }

  async function toggleMonthDay(day: string) {
    if (!expandedHabit || !loadedMonth || loadedMonth.habitId !== expandedHabit.id || isMonthStale) return;
    const checked = !loadedMonth.dates.includes(day);
    if (!(await persistMark(expandedHabit.id, day, checked))) return;
    setLoadedMonth((current) => current && current.habitId === expandedHabit.id ? {
      ...current,
      dates: checked
        ? current.dates.includes(day) ? current.dates : [...current.dates, day].sort()
        : current.dates.filter((dateValue) => dateValue !== day),
    } : current);
    setList((current) => {
      if (current.kind !== 'ready') return current;
      const pageDate = current.loaded.page.date;
      if (day < shiftDay(pageDate, -6) || day > pageDate) return current;
      return {
        ...current,
        loaded: {
          ...current.loaded,
          page: {
            ...current.loaded.page,
            items: current.loaded.page.items.map((item) => item.id === expandedHabit.id
              ? withToggledDate(item, day, checked, pageDate) : item),
          },
        },
      };
    });
  }

  function openDeleteDialog() {
    if (!expandedHabit || savingHabits.has(expandedHabit.id)) return;
    setFailedDelete(false);
    deleteDialogRef.current?.showModal();
  }

  function closeDeleteDialog() {
    if (deletingDelete) return;
    deleteDialogRef.current?.close();
  }

  async function deleteExpandedHabit() {
    if (!expandedHabit || deletingDelete || savingHabits.has(expandedHabit.id)) return;
    const habitId = expandedHabit.id;
    setDeletingDelete(true);
    setFailedDelete(false);
    try {
      await deleteHabit({ habit_id: habitId });
    } catch {
      setDeletingDelete(false);
      setFailedDelete(true);
      return;
    }
    setDeletingDelete(false);
    deleteDialogRef.current?.close();
    setList((current) => current.kind === 'ready' ? {
      ...current,
      loaded: {
        ...current.loaded,
        page: {
          ...current.loaded.page,
          items: current.loaded.page.items.filter((item) => item.id !== habitId),
        },
      },
    } : current);
    setExpandedHabit(undefined);
    onHabitDeleted();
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

  if (expandedHabit) {
    return (
      <>
        <HabitMonthPanel
          habitName={expandedHabit.name}
          monthStartDate={viewedMonth}
          loaded={loadedMonth?.habitId === expandedHabit.id ? loadedMonth : undefined}
          stale={isMonthStale}
          failed={monthFailed}
          disabled={savingHabits.has(expandedHabit.id) || isRefreshing || isMonthStale}
          deleteDisabled={savingHabits.has(expandedHabit.id)}
          titleRef={monthTitleRef}
          onPreviousMonth={() => setViewedMonth((current) => shiftMonth(current, -1))}
          onNextMonth={() => setViewedMonth((current) => shiftMonth(current, 1))}
          onToggleDay={toggleMonthDay}
          onCollapse={collapseMonth}
          onRetry={() => setMonthAttempt((value) => value + 1)}
          onDeleteClick={openDeleteDialog}
        />
        <HabitDeleteDialog
          habitName={expandedHabit.name}
          deleting={deletingDelete}
          failed={failedDelete}
          dialogRef={deleteDialogRef}
          onConfirm={() => void deleteExpandedHabit()}
          onCancel={closeDeleteDialog}
        />
      </>
    );
  }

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
            <div className="habit-card-header">
              <span className="habit-name">{habit.name}</span>
              <button type="button" id={`habit-expand-${habit.id}`} className="dashboard-button habit-month-toggle"
                aria-label={`Развернуть месяц: ${habit.name}`} aria-expanded={false} aria-controls="habit-month-panel"
                onClick={() => expandHabit(habit)}>
                <span aria-hidden="true">▾</span>
              </button>
            </div>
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

export function HabitsTile({ selectedDate, todayPresses }: { selectedDate: string; todayPresses: number }) {
  const [revision, setRevision] = useState(0);
  const [pendingMarks] = useState(() => new Map<string, Promise<void>>());
  const titleRef = useRef<HTMLHeadingElement>(null);

  return (
    <section className="dashboard-tile" aria-labelledby="habits-title">
      <h2 id="habits-title" ref={titleRef} tabIndex={-1}>Привычки</h2>
      <p className="dashboard-note">Отметки на <time dateTime={selectedDate}>{displayDay(selectedDate)}</time></p>
      <HabitForm onCreated={() => setRevision((value) => value + 1)} />
      {/* При смене дня прежний список остаётся видимым до загрузки новой страницы. */}
      <HabitsForDay date={selectedDate} revision={revision} todayPresses={todayPresses} pendingMarks={pendingMarks}
        onHabitDeleted={() => {
          setRevision((value) => value + 1);
          titleRef.current?.focus();
        }} />
    </section>
  );
}
