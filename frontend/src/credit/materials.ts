import type { Data, Material } from './api';

export const maxMaterials = 20;
export const materialCategories = { diploma: 'Диплом', presentation: 'Презентация', photo: 'Фото', other: 'Другое подтверждение' };
export const isEvidence = (category: string) => category === 'diploma' || category === 'other';

export function materialCategory(data: Data, material: Material): string {
  return data.file_categories?.[material.id] || material.category;
}

export function changeMaterialCategory(data: Data, id: string, category: string): Data {
  const primary = data.primary_file_id === id && !isEvidence(category) ? null : data.primary_file_id;
  return { ...data, file_categories: { ...data.file_categories, [id]: category }, primary_file_id: primary || (isEvidence(category) ? id : null) };
}

export function removeMaterial(data: Data, id: string): Data {
  const categories = { ...data.file_categories };
  delete categories[id];
  return { ...data, file_ids: data.file_ids.filter(value => value !== id), file_categories: categories, primary_file_id: data.primary_file_id === id ? null : data.primary_file_id };
}

export function attachmentCount(fileIds: string[], entries: SelectedMaterial[]): number {
  return new Set([...fileIds, ...entries.filter(entry => entry.status !== 'saved').map(entry => entry.material?.id || 'pending:' + entry.key)]).size;
}

export function artifactLinks(text: string): string[] {
  return [...new Set((text.match(/https?:\/\/[^\s<>"']+/gi) || []).map(value => {
    let link = value.replace(/[.,;]+$/, '');
    for (const [open, close] of [['(', ')'], ['[', ']']]) {
      while (link.endsWith(close) && link.split(close).length > link.split(open).length) link = link.slice(0, -1);
    }
    return link;
  }))];
}

export type SelectedMaterial = {
  key: string;
  file: File;
  category: string;
  status: 'queued' | 'uploading' | 'saving' | 'saved' | 'error';
  material?: Material;
  error?: string;
};

export async function uploadMaterials(entries: SelectedMaterial[], actions: {
  prepare: () => Promise<unknown>;
  upload: (entry: SelectedMaterial) => Promise<Material>;
  attach: (material: Material) => Promise<unknown>;
  changed: (entry: SelectedMaterial) => void;
}) {
  const failed = (entry: SelectedMaterial, error: unknown, stage: string) => actions.changed({
    ...entry, status: 'error',
    error: stage + ' ' + (error instanceof Error ? error.message : 'Попробуйте ещё раз.'),
  });
  try { await actions.prepare(); }
  catch (error) { entries.forEach(entry => failed(entry, error, 'Не удалось сохранить черновик перед загрузкой.')); return; }
  for (let entry of entries) {
    try {
      actions.changed({ ...entry, status: 'uploading', error: '' });
      const material = entry.material || await actions.upload(entry);
      entry = { ...entry, material, status: 'saving', error: '' };
      actions.changed(entry);
      await actions.attach(material);
      actions.changed({ ...entry, status: 'saved' });
    } catch (error) { failed(entry, error, entry.material ? 'Файл загружен, но сохранить его в заявке не удалось.' : 'Файл не прикреплён.'); }
  }
}
