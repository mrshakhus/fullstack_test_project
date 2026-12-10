import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

const root = document.getElementById('root');

if (root === null) {
  throw new Error('Missing React root element');
}

createRoot(root).render(
  <StrictMode>
    <main>
      <h1>DaySpace</h1>
      <p>Личный кабинет в разработке.</p>
    </main>
  </StrictMode>,
);
