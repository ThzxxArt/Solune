import { t } from './i18n'

/** Localized label for any media item kind (top-level or nested). */
export function kindLabel(kind: string): string {
  const labels: Record<string, string> = {
    movie: t('电影'),
    series: t('电视剧'),
    'series.season': t('季'),
    'series.episode': t('剧集'),
    variety: t('综艺'),
    'variety.episode': t('期'),
    short_drama: t('短剧'),
    'short_drama.episode': t('短剧集'),
    short_video: t('短视频'),
    music: t('音乐专辑'),
    'music.track': t('曲目'),
    photo: t('相册'),
    'photo.image': t('照片'),
  }
  return labels[kind] || kind
}
