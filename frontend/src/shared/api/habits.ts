import type {
  CreateHabitApiHabitsPostData,
  DeleteHabitApiHabitsHabitIdDeleteData,
  HabitForDay,
  HabitHistoryApiHabitsHabitIdCompletionsGetData,
  HabitHistoryRead,
  HabitListRead,
  HabitRead,
  ListHabitsApiHabitsGetData,
  MarkHabitDayApiHabitsHabitIdCompletionsDatePutData,
  RenameHabitApiHabitsHabitIdPatchData,
} from './generated/types.gen';
import { shiftDay } from '../lib/calendar-date';
import { apiRequest } from './request';

const habitsPath: ListHabitsApiHabitsGetData['url'] = '/api/habits';
function completionsPath(habitId: string): `/api/habits/${string}/completions` {
  return `${habitsPath}/${encodeURIComponent(habitId)}/completions`;
}

function isHabit(value: unknown): value is HabitRead {
  return typeof value === 'object' && value !== null
    && 'id' in value && typeof value.id === 'string'
    && 'name' in value && typeof value.name === 'string';
}

function hasIsoDays(value: unknown): boolean {
  return Array.isArray(value)
    && value.every((day: unknown) => typeof day === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(day));
}

function isHabitForDay(value: unknown): value is HabitForDay {
  return isHabit(value) && 'completed' in value && typeof value.completed === 'boolean'
    && 'completed_dates' in value && hasIsoDays(value.completed_dates);
}

function isHabitList(value: unknown): value is HabitListRead {
  return typeof value === 'object' && value !== null
    && 'date' in value && typeof value.date === 'string'
    && 'items' in value && Array.isArray(value.items) && value.items.every(isHabitForDay)
    && 'next_offset' in value && (value.next_offset === null
      || (typeof value.next_offset === 'number' && Number.isSafeInteger(value.next_offset) && value.next_offset >= 0));
}

function isHistory(value: unknown): value is HabitHistoryRead {
  return typeof value === 'object' && value !== null
    && 'completed_dates' in value && hasIsoDays(value.completed_dates);
}

function expectStatus(response: Response, status: number) {
  if (response.status !== status) {
    throw new Error(`Habits API returned HTTP ${response.status}`);
  }
}

export async function listHabits(
  { date, offset }: ListHabitsApiHabitsGetData['query'], signal?: AbortSignal,
): Promise<HabitListRead> {
  const params = new URLSearchParams({ date });
  if (offset !== undefined) {
    params.set('offset', String(offset));
  }
  const response = await apiRequest(`${habitsPath}?${params}`, { signal });
  expectStatus(response, 200);
  const body: unknown = await response.json();
  const weekStart = shiftDay(date, -6);
  if (!isHabitList(body) || body.date !== date
    || body.items.some((item) => item.completed_dates.some((day) => day < weekStart || day > date))) {
    throw new Error('Unexpected habits list response');
  }
  return body;
}

export async function createHabit(habit: CreateHabitApiHabitsPostData['body']): Promise<HabitRead> {
  const response = await apiRequest(habitsPath, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(habit),
  });
  expectStatus(response, 201);
  const body: unknown = await response.json();
  if (!isHabit(body)) {
    throw new Error('Unexpected new habit response');
  }
  return body;
}

export async function renameHabit(
  { habit_id }: RenameHabitApiHabitsHabitIdPatchData['path'],
  habit: RenameHabitApiHabitsHabitIdPatchData['body'],
): Promise<HabitRead> {
  const response = await apiRequest(`${habitsPath}/${encodeURIComponent(habit_id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(habit),
  });
  expectStatus(response, 200);
  const body: unknown = await response.json();
  if (!isHabit(body)) {
    throw new Error('Unexpected renamed habit response');
  }
  return body;
}

export async function setHabitCompletion(
  { habit_id, date }: MarkHabitDayApiHabitsHabitIdCompletionsDatePutData['path'], completed: boolean,
): Promise<void> {
  const response = await apiRequest(`${completionsPath(habit_id)}/${encodeURIComponent(date)}`, {
    method: completed ? 'PUT' : 'DELETE',
  });
  expectStatus(response, 204);
}

export async function deleteHabit(
  { habit_id }: DeleteHabitApiHabitsHabitIdDeleteData['path'],
): Promise<void> {
  const response = await apiRequest(`${habitsPath}/${encodeURIComponent(habit_id)}`, { method: 'DELETE' });
  expectStatus(response, 204);
}

type MonthData = HabitHistoryApiHabitsHabitIdCompletionsGetData;

export async function loadHabitMonth(
  { habit_id }: MonthData['path'], { from_date, to_date }: MonthData['query'], signal: AbortSignal,
): Promise<HabitHistoryRead> {
  const params = new URLSearchParams({ from_date, to_date });
  const response = await apiRequest(`${completionsPath(habit_id)}?${params}`, { signal });
  expectStatus(response, 200);
  const body: unknown = await response.json();
  if (!isHistory(body) || body.completed_dates.some((day) => day < from_date || day > to_date)) {
    throw new Error('Unexpected habit month response');
  }
  return body;
}
