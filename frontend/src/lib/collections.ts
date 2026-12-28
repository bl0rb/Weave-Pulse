import type { Translate } from '@/i18n/provider';

export const NONE_COLLECTION = '__none__';

export const collectionLabel = (collection: string, t: Translate) =>
  collection === NONE_COLLECTION ? t('common.noCollection') : collection;

export const collectionLabels = (collections: readonly string[], t: Translate) =>
  collections.map((collection) => collectionLabel(collection, t)).join(', ');
