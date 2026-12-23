export const firstDay = '0001-01-01';
export const lastDay = '9999-12-31';

const formatter = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'long', timeZone: 'UTC' });
const weekdayFormatter = new Intl.DateTimeFormat('ru-RU', { weekday: 'short', timeZone: 'UTC' });
const monthFormatter = new Intl.DateTimeFormat('ru-RU', { month: 'long', year: 'numeric', timeZone: 'UTC' });
const shortMonthNames = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'] as const;

function calendarDate(year: number, month: number, day: number): string {
  return `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

export function localToday(): string {
  const now = new Date();
  return calendarDate(now.getFullYear(), now.getMonth() + 1, now.getDate());
}

export function shiftDay(day: string, delta: number): string {
  // Дата уже выбрана: UTC здесь только для календарной арифметики без переходов на летнее время.
  const shifted = new Date(`${day}T00:00:00Z`);
  shifted.setUTCDate(shifted.getUTCDate() + delta);
  const year = shifted.getUTCFullYear();
  if (year < 1) return firstDay;
  if (year > 9999) return lastDay;
  return calendarDate(year, shifted.getUTCMonth() + 1, shifted.getUTCDate());
}

export function displayDay(day: string): string {
  return formatter.format(new Date(`${day}T00:00:00Z`));
}

export function weekdayLabel(day: string): string {
  const weekday = weekdayFormatter.format(new Date(`${day}T00:00:00Z`));
  return weekday.charAt(0).toUpperCase() + weekday.slice(1);
}

export function monthStart(day: string): string {
  return `${day.slice(0, 7)}-01`;
}

export function monthEnd(start: string): string {
  const lastDayOfMonth = new Date(Date.UTC(
    Number(start.slice(0, 4)), Number(start.slice(5, 7)), 0,
  ));
  return calendarDate(
    lastDayOfMonth.getUTCFullYear(), lastDayOfMonth.getUTCMonth() + 1, lastDayOfMonth.getUTCDate(),
  );
}

export function shiftMonth(start: string, delta: number): string {
  const totalMonths = Number(start.slice(0, 4)) * 12 + (Number(start.slice(5, 7)) - 1) + delta;
  const year = Math.floor(totalMonths / 12);
  const month = (totalMonths % 12) + 1;
  if (year < 1) return monthStart(firstDay);
  if (year > 9999) return monthStart(lastDay);
  return calendarDate(year, month, 1);
}

export function shortMonthName(month: number): string {
  return shortMonthNames[month - 1] ?? '';
}

export function monthLabel(start: string): string {
  const label = monthFormatter.format(new Date(`${start}T00:00:00Z`));
  return label.charAt(0).toUpperCase() + label.slice(1);
}
