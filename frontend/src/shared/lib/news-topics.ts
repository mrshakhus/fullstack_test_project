import type { NewsTopic } from '../api/generated/types.gen';

export const newsTopicLabels: Record<NewsTopic, string> = {
  space_and_astronomy: 'Космос и астрономия',
  engineering_and_technology: 'Инженерия и технологии',
  earth_and_environment: 'Земля и экология',
  physics_and_chemistry: 'Физика и химия',
  biology_and_evolution: 'Биология и эволюция',
  energy: 'Энергетика',
  health_medicine_and_nutrition: 'Здоровье, медицина и питание',
  psychology_and_behavior: 'Психология и поведение',
  history_and_archaeology: 'История и археология',
  education: 'Образование',
  business_and_industry: 'Бизнес и индустрия',
  ai_and_computing: 'ИИ и вычисления',
};

export function isNewsTopic(value: string): value is NewsTopic {
  return Object.hasOwn(newsTopicLabels, value);
}

export const newsTopicCodes = Object.keys(newsTopicLabels).filter(isNewsTopic);
