import { useRef, useState } from 'react';
import { displayDay } from '../../shared/lib/calendar-date';
import { dealTarotCards, getTarotCard, type TarotCard } from './tarot-cards';
import './tarot.css';

const storageKey = 'dayspace:tarot-choices';
type ChoicesByDate = Record<string, string | undefined>;

function loadChoices(): ChoicesByDate {
  const choices: ChoicesByDate = {};
  try {
    const stored = window.localStorage.getItem(storageKey);
    const data: unknown = stored === null ? null : JSON.parse(stored);
    if (typeof data === 'object' && data !== null && !Array.isArray(data)) {
      const entries: [string, unknown][] = Object.entries(data);
      for (const [date, id] of entries) {
        if (/^\d{4}-\d{2}-\d{2}$/.test(date) && typeof id === 'string' && getTarotCard(id)) choices[date] = id;
      }
    }
  } catch {
    // Недоступное или повреждённое хранилище не мешает открыть карту.
  }
  return choices;
}

function TarotHand({ onChoose }: { onChoose: (card: TarotCard) => void }) {
  const [hand] = useState(dealTarotCards);

  return (
    <div className="tarot-hand" role="group" aria-label="Закрытые карты">
      {hand.map((card, index) => (
        <button
          key={card.id}
          type="button"
          className="tarot-back"
          aria-label={`Открыть карту ${index + 1}`}
          onClick={() => onChoose(card)}
        >
          <span aria-hidden="true">✧</span>
        </button>
      ))}
    </div>
  );
}

export function TarotTile({ selectedDate }: { selectedDate: string }) {
  const [choices, setChoices] = useState(loadChoices);
  const [saveFailed, setSaveFailed] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  const chosenId = choices[selectedDate];
  const card = chosenId === undefined ? undefined : getTarotCard(chosenId);

  function chooseCard(choice: TarotCard) {
    if (chosenId !== undefined) return;
    // Сохраняем уже сделанный выбор, даже если он появился в другой вкладке после открытия этой.
    const stored = loadChoices();
    const next = { ...choices, ...stored, [selectedDate]: stored[selectedDate] ?? choice.id };
    setChoices(next);
    if (stored[selectedDate] === undefined) {
      try {
        window.localStorage.setItem(storageKey, JSON.stringify(next));
        setSaveFailed(false);
      } catch {
        setSaveFailed(true);
      }
    }
    // Кнопки удаляются после выбора; оставляем фокус внутри плитки.
    title.current?.focus();
  }

  return (
    <section className="dashboard-tile" aria-labelledby="tarot-title">
      <h2 id="tarot-title" ref={title} tabIndex={-1}>Таро</h2>
      <p className="dashboard-note">Выбранный день: <time dateTime={selectedDate}>{displayDay(selectedDate)}</time></p>
      <p className="dashboard-note">Это игра, а не предсказание. На каждую дату можно открыть только одну карту.</p>
      {!card && <TarotHand key={selectedDate} onChoose={chooseCard} />}
      <div role="status" aria-atomic="true">
        {card && (
          <div className="tarot-result">
            <span className="tarot-symbol" aria-hidden="true">{card.symbol}</span>
            <div>
              <h3>{card.name}</h3>
              <p>{card.text}</p>
            </div>
          </div>
        )}
      </div>
      {saveFailed && (
        <p className="tarot-warning" role="status">Не удалось сохранить выбор в браузере. Несохранённые карты пропадут после перезагрузки.</p>
      )}
    </section>
  );
}
