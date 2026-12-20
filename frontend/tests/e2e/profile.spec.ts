import { expect, test } from '@playwright/test';

test('новый гость может сохранить и отредактировать профиль с проверкой после перезагрузки', async ({ page }) => {
  await page.goto('/');
  const birthDate = page.getByLabel('Дата рождения');
  const space = page.getByRole('checkbox', { name: 'Космос и астрономия' });
  const energy = page.getByRole('checkbox', { name: 'Энергетика' });
  const save = page.getByRole('button', { name: 'Сохранить профиль' });
  const status = page.getByRole('region', { name: 'Гостевой профиль' }).getByRole('status');

  await expect(birthDate).toHaveValue('');
  await birthDate.fill('2000-05-01');
  await space.check();
  await save.click();
  await expect(status).toHaveText('Профиль сохранён.');

  await page.reload();
  await expect(birthDate).toHaveValue('2000-05-01');
  await expect(space).toBeChecked();
  await expect(energy).not.toBeChecked();

  await birthDate.fill('2001-11-15');
  await space.uncheck();
  await energy.check();
  await save.click();
  await expect(status).toHaveText('Профиль сохранён.');

  await page.reload();
  await expect(birthDate).toHaveValue('2001-11-15');
  await expect(space).not.toBeChecked();
  await expect(energy).toBeChecked();
});
