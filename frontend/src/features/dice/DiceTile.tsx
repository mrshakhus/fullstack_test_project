import { useRef, useState } from 'react';
import { displayDay } from '../../shared/lib/calendar-date';
import './dice.css';

const storageKey = 'dayspace:dice-rolls';
const faces = [1, 2, 3, 4, 5, 6] as const;
type DiceFace = (typeof faces)[number];
type RollsByDate = Record<string, DiceFace | undefined>;
type DiceState = { rollsByDate: RollsByDate; storageUnavailable: boolean };

const pipSlots = [0, 1, 2, 3, 4, 5, 6, 7, 8];
const pipsByFace: Record<DiceFace, readonly number[]> = {
  1: [4],
  2: [0, 8],
  3: [0, 4, 8],
  4: [0, 2, 6, 8],
  5: [0, 2, 4, 6, 8],
  6: [0, 2, 3, 5, 6, 8],
};

function isDiceFace(value: unknown): value is DiceFace {
  return faces.some((face) => face === value);
}

function loadDiceState(): DiceState {
  const rollsByDate: RollsByDate = {};
  try {
    const stored = window.localStorage.getItem(storageKey);
    const data: unknown = stored === null ? null : JSON.parse(stored);
    if (typeof data === 'object' && data !== null && !Array.isArray(data)) {
      const entries: [string, unknown][] = Object.entries(data);
      for (const [date, face] of entries) {
        if (/^\d{4}-\d{2}-\d{2}$/.test(date) && isDiceFace(face)) rollsByDate[date] = face;
      }
    }
    return { rollsByDate, storageUnavailable: false };
  } catch {
    return { rollsByDate, storageUnavailable: true };
  }
}

function saveRolls(rollsByDate: RollsByDate): boolean {
  try {
    window.localStorage.setItem(storageKey, JSON.stringify(rollsByDate));
    return true;
  } catch {
    return false;
  }
}

export function DiceTile({ selectedDate }: { selectedDate: string }) {
  const [{ rollsByDate, storageUnavailable }, setDiceState] = useState(loadDiceState);
  const die = useRef<HTMLDivElement>(null);
  const face = rollsByDate[selectedDate];

  function rollDice() {
    const result = faces[Math.floor(Math.random() * faces.length)];
    const nextRolls = { ...rollsByDate, [selectedDate]: result };
    setDiceState({ rollsByDate: nextRolls, storageUnavailable: !saveRolls(nextRolls) });

    if (die.current && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      die.current.getAnimations().forEach((animation) => animation.cancel());
      die.current.animate(
        [{ transform: 'rotate(0deg)' }, { transform: 'rotate(13deg)' }, { transform: 'rotate(0deg)' }],
        { duration: 240, easing: 'ease-in-out' },
      );
    }
  }

  return (
    <section className="dashboard-tile dashboard-dice" aria-labelledby="dice-title">
      <h2 id="dice-title">Кубик</h2>
      <p className="dashboard-note">Выбранный день: <time dateTime={selectedDate}>{displayDay(selectedDate)}</time></p>
      <div className="dice-controls">
        <div
          key={selectedDate}
          ref={die}
          className="dice-face"
          role="img"
          aria-label={face === undefined ? 'Кубик ещё не брошен' : `Грань кубика: ${face}`}
        >
          {face === undefined ? <span className="dice-placeholder">?</span> : pipSlots.map((slot) => (
            <span key={slot} className={pipsByFace[face].includes(slot) ? 'dice-pip' : undefined} />
          ))}
        </div>
        <div>
          <p className="dice-result" role="status">{face === undefined ? null : `Выпало: ${face}`}</p>
          <button type="button" className="dashboard-button dashboard-button-primary" onClick={rollDice}>
            {face === undefined ? 'Бросить кубик' : 'Бросить ещё раз'}
          </button>
        </div>
      </div>
      <p className="dice-note">Можно перебрасывать сколько угодно. Браузер запоминает последний бросок на каждый день.</p>
      {storageUnavailable && (
        <p className="dice-warning">Не удалось сохранить броски в браузере. После перезагрузки новые результаты пропадут.</p>
      )}
    </section>
  );
}
