import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { ProfilePage } from './pages/profile/ProfilePage';

const root = document.getElementById('root');

if (root === null) {
  throw new Error('Missing React root element');
}

createRoot(root).render(
  <StrictMode>
    <ProfilePage />
  </StrictMode>,
);
