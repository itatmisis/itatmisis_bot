import type { Catalog, CatalogData } from './api';

export type CatalogOption = Pick<Catalog, 'id' | 'data'> & Partial<Pick<Catalog, 'verified'>>;

const PUNCT_RE = /[^0-9a-zа-яё]+/gi;
const STOP_WORDS = new Set(['и', 'в', 'во', 'на', 'по', 'с', 'со', 'к', 'о', 'об', 'от', 'до', 'для', 'при', 'или', 'курс']);

export function normalizeText(value: string): string {
  return value.trim().toLowerCase().replace(/ё/g, 'е').replace(PUNCT_RE, ' ').replace(/\s+/g, ' ').trim();
}

function tokens(value: string): string[] {
  const norm = normalizeText(value);
  return norm ? norm.split(' ') : [];
}

export function normalizeTeacherKey(teacher: string): string {
  const parts = tokens(teacher);
  if (!parts.length) return '';
  const full = parts.filter(t => t.length >= 2).sort();
  const initials = parts.filter(t => t.length === 1);
  return full.length ? [...full, ...initials].join(' ') : [...parts].sort().join(' ');
}

export function teachersMatch(left: string, right: string): boolean {
  const lk = normalizeTeacherKey(left);
  const rk = normalizeTeacherKey(right);
  if (!lk || !rk) return false;
  if (lk === rk) return true;

  const lParts = tokens(left);
  const rParts = tokens(right);
  const lFull = lParts.filter(t => t.length >= 2);
  const lInit = lParts.filter(t => t.length === 1);
  const rFull = rParts.filter(t => t.length >= 2);
  const rInit = rParts.filter(t => t.length === 1);

  const rFullSet = new Set(rFull);
  const shared = lFull.filter(w => rFullSet.has(w));
  if (!shared.some(w => w.length >= 3)) return false;

  const sharedSet = new Set(shared);
  const lRest = lFull.filter(w => !sharedSet.has(w));
  const rRest = rFull.filter(w => !sharedSet.has(w));

  if (lRest.length && rInit.length && !rRest.length) {
    const letters = lRest.map(w => w[0]);
    return rInit.every(ch => letters.includes(ch));
  }
  if (rRest.length && lInit.length && !lRest.length) {
    const letters = rRest.map(w => w[0]);
    return lInit.every(ch => letters.includes(ch));
  }
  if ((!lRest.length && !lInit.length) || (!rRest.length && !rInit.length)) {
    return true;
  }
  return false;
}

function acronym(value: string): string {
  const parts = tokens(value);
  return parts.length >= 2 ? parts.map(t => t[0]).join('') : '';
}

export function matchesCatalogQuery(item: { data: CatalogData }, query: string): boolean {
  const q = normalizeText(query);
  if (!q) return true;
  const haystacks = [item.data.name, item.data.teacher, ...(item.data.aliases || [])];
  if (haystacks.some(h => normalizeText(h || '').includes(q))) return true;
  if (q.length >= 3 && haystacks.some(h => acronym(h || '') === q)) return true;
  return false;
}

export function sortCatalogItems<T extends CatalogOption>(items: T[]): T[] {
  return [...items].sort((a, b) => {
    const va = a.verified ? 1 : 0;
    const vb = b.verified ? 1 : 0;
    if (va !== vb) return vb - va;
    return (a.data.name || '').localeCompare(b.data.name || '', 'ru');
  });
}

export function findSimilarCatalogItems<T extends CatalogOption>(
  items: T[],
  kind: 'course' | 'competition',
  name: string,
  teacher: string,
  limit = 4,
): T[] {
  const qName = normalizeText(name);
  const qTeacher = normalizeText(teacher);
  if (!qName && !qTeacher) return [];

  const qWords = new Set(tokens(name).filter(w => w.length >= 3 && !STOP_WORDS.has(w)));
  const qTeacherWords = new Set(tokens(teacher).filter(w => w.length >= 3));

  const scored: { score: number; item: T }[] = [];
  for (const item of items) {
    const allNames = [item.data.name, ...(item.data.aliases || [])].filter(Boolean);
    const normNames = allNames.map(normalizeText).filter(Boolean);
    let score = 0;

    if (qName) {
      if (normNames.includes(qName)) {
        score += 100;
      } else if (qName.length >= 3 && normNames.some(c => c.length >= 3 && (c.includes(qName) || qName.includes(c)))) {
        score += 65;
      } else if (qName.length >= 3 && normNames.some(c => acronym(c) === qName || (acronym(qName).length >= 3 && acronym(qName) === c))) {
        score += 75;
      } else if (qWords.size) {
        let best = 0;
        for (const cand of normNames) {
          const cWords = new Set(cand.split(' ').filter(w => w.length >= 3 && !STOP_WORDS.has(w)));
          if (!cWords.size) continue;
          let inter = 0;
          for (const w of qWords) if (cWords.has(w)) inter += 1;
          if (inter) {
            const ratio = inter / Math.min(qWords.size, cWords.size);
            if (ratio > best) best = ratio;
          }
        }
        if (best >= 0.5) score += Math.round(55 * best);
      }
    }

    if (kind === 'course' && qTeacher && item.data.teacher) {
      if (teachersMatch(teacher, item.data.teacher)) {
        score += 50;
      } else if (qTeacherWords.size) {
        const tWords = tokens(item.data.teacher).filter(w => w.length >= 3);
        if (tWords.some(w => qTeacherWords.has(w))) score += 35;
      }
    }

    if (score < 35) continue;
    if (item.verified) score += 15;
    if (item.data.restricted) score += 5;
    scored.push({ score, item });
  }

  scored.sort((a, b) => {
    const va = a.item.verified ? 1 : 0;
    const vb = b.item.verified ? 1 : 0;
    if (va !== vb) return vb - va;
    if (a.score !== b.score) return b.score - a.score;
    const ra = a.item.data.restricted ? 1 : 0;
    const rb = b.item.data.restricted ? 1 : 0;
    if (ra !== rb) return rb - ra;
    return (a.item.data.name || '').localeCompare(b.item.data.name || '', 'ru');
  });

  return scored.slice(0, limit).map(s => s.item);
}
