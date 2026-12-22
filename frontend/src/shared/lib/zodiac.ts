import type { ZodiacSign } from '../api/generated/types.gen';

export const zodiacLabels: Record<ZodiacSign, string> = {
  aquarius: 'Водолей',
  pisces: 'Рыбы',
  aries: 'Овен',
  taurus: 'Телец',
  gemini: 'Близнецы',
  cancer: 'Рак',
  leo: 'Лев',
  virgo: 'Дева',
  libra: 'Весы',
  scorpio: 'Скорпион',
  sagittarius: 'Стрелец',
  capricorn: 'Козерог',
};

export const zodiacSymbols: Record<ZodiacSign, string> = {
  aquarius: '\u2652\uFE0E',
  pisces: '\u2653\uFE0E',
  aries: '\u2648\uFE0E',
  taurus: '\u2649\uFE0E',
  gemini: '\u264A\uFE0E',
  cancer: '\u264B\uFE0E',
  leo: '\u264C\uFE0E',
  virgo: '\u264D\uFE0E',
  libra: '\u264E\uFE0E',
  scorpio: '\u264F\uFE0E',
  sagittarius: '\u2650\uFE0E',
  capricorn: '\u2651\uFE0E',
};
