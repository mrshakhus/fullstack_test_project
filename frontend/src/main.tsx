import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { DashboardPage } from './pages/dashboard/DashboardPage';

const root = document.getElementById('root');

if (root === null) {
  throw new Error('Missing React root element');
}

createRoot(root).render(
  <StrictMode>
    <DashboardPage />
  </StrictMode>,
);
